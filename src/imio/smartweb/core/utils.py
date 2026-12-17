# -*- coding: utf-8 -*-

from Acquisition import aq_parent
from collective.taxonomy import LEGACY_PATH_SEPARATOR
from collective.taxonomy import PATH_SEPARATOR
from collective.taxonomy import PRETTY_PATH_SEPARATOR
from collective.taxonomy.interfaces import ITaxonomy
from contextlib import contextmanager
from http.cookiejar import DefaultCookiePolicy
from imio.smartweb.common.utils import translate_vocabulary_term
from imio.smartweb.core.config import DIRECTORY_URL
from imio.smartweb.core.config import EVENTS_URL
from imio.smartweb.core.config import NEWS_URL
from imio.smartweb.core.contents import IFolder
from more_itertools import chunked
from plone import api
from plone.app.multilingual.interfaces import ILanguageRootFolder
from plone.behavior.interfaces import IBehavior
from plone.dexterity.interfaces import IDexterityContent
from plone.locking.interfaces import ILockable
from plone.observability.spans import start_span
from plone.registry.interfaces import IRegistry
from Products.CMFPlone.defaultpage import get_default_page
from Products.CMFPlone.interfaces.siteroot import IPloneSiteRoot
from Products.CMFPlone.utils import base_hasattr
from urllib.parse import urlparse, urlunparse
from zope.component import getSiteManager
from zope.component import getUtility
from zope.component import queryMultiAdapter
from zope.component.hooks import getSite

import base64
import hashlib
import json
import logging
import os
import re
import requests
import threading

logger = logging.getLogger("imio.smartweb.core")

# One HTTP session per Zope worker thread: get_json keeps its connections to the
# authentic sources open (keep-alive) instead of paying DNS, TCP and TLS on each
# call. A requests.Session is not thread-safe, hence one per thread. It stores
# no cookie, so a request never carries one set by an earlier answer.
_http = threading.local()


def http_session():
    session = getattr(_http, "session", None)
    if session is None:
        session = _http.session = requests.Session()
        session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    return session


def get_category(context):
    if not base_hasattr(context, "category_name"):
        return
    field_name = "taxonomy_{}".format(context.category_name)
    taxonomy_name = "collective.taxonomy.{}".format(context.category_name)
    term = getattr(context, field_name)
    if not term:
        return
    current_lang = api.portal.get_current_language()[:2]
    sm = getSiteManager()
    utility = sm.queryUtility(ITaxonomy, name=taxonomy_name)
    value = utility.translate(
        term,
        context=context,
        target_language=current_lang,
    )
    return value


def get_categories():
    sm = getSiteManager()
    return sm.queryUtility(ITaxonomy, name="collective.taxonomy.page_category")


def concat_voca_term(term1, term2):
    return "{0}-{1}".format(term1, term2)


def concat_voca_title(title1, title2):
    return "{0} - {1}".format(title1, title2)


def remote_source(url):
    """The authentic source an URL points to: news, events, directory or other"""
    for source, base_url in (
        ("news", NEWS_URL),
        ("events", EVENTS_URL),
        ("directory", DIRECTORY_URL),
    ):
        if url.startswith(base_url):
            return source
    return "other"


def get_json(url, auth=None, timeout=5):
    """JSON of a GET request, or None for every problem.

    The ``smartweb.remote`` span tells what the problem was: the callers can't.
    """
    language = api.portal.get_current_language()
    headers = {"Accept": "application/json", "Cookie": f"I18N_LANGUAGE={language}"}
    if auth is not None:
        headers["Authorization"] = auth
    attributes = {"smartweb.remote.source": remote_source(url)}
    with start_span("smartweb.remote", attributes) as span:
        outcome, data = _request_json(url, headers, timeout)
        if span is not None:
            span.set_attribute("smartweb.remote.outcome", outcome)
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                span.set_attribute("smartweb.remote.items", len(data["items"]))
            if outcome not in ("ok", "empty"):
                from opentelemetry.trace import StatusCode

                span.set_status(StatusCode.ERROR, outcome)
        return data


def _request_json(url, headers, timeout):
    """(outcome, JSON) of a GET request"""
    try:
        response = http_session().get(url, headers=headers, timeout=timeout)
    except requests.exceptions.Timeout:
        logger.warning(f"Timeout raised for requests : {url}")
        return "timeout", None
    except Exception:
        return "error", None
    if response.status_code != 200:
        return f"http_{response.status_code}", None
    if not response.text:
        return "empty", None
    return "ok", json.loads(response.text)


def get_wca_token(client_id, client_secret):
    username = os.environ.get(
        "SSO_APPS_USER_USERNAME", "imio-apps-smartweb_belleville-ac"
    )
    password = os.environ.get("SSO_APPS_USER_PASSWORD", "")

    payload = {
        "grant_type": "password",
        "client_id": client_id,
        "client_secret": client_secret,
        "username": username,
        "password": password,
        "scope": ["openid"],
    }
    if not client_id or not client_secret:
        return (username, password)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
    }
    sso_apps_url = os.environ.get(
        "SSO_APPS_URL",
        "https://keycloak.127.0.0.1.nip.io/realms/imio/protocol/openid-connect/token",
    )
    response = requests.post(sso_apps_url, headers=headers, data=payload, timeout=10)
    id_token = response.json().get("id_token")
    return "Bearer {0}".format(id_token)


def get_card_category(item, show_categories_or_topics):
    """Label shown on a remote item card, from its catalog metadata.

    ``local_category`` is usually a plain string but some authentic sources
    still send a ``{token, title}`` dict. ``topics`` holds tokens, or
    ``{token, title}`` dicts with ``fullobjects`` (detail view).
    """
    if show_categories_or_topics == "category":
        local_category = item.get("local_category")
        if local_category:
            if isinstance(local_category, str):
                return local_category
            return local_category.get("title", "")
        return item.get("category_title") or ""
    if show_categories_or_topics == "topic":
        topics = item.get("topics")
        if topics:
            topic = topics[0]
            if isinstance(topic, dict):
                topic = topic.get("token")
            return translate_vocabulary_term("imio.smartweb.vocabulary.Topics", topic)
    return ""


def hash_md5(text):
    return hashlib.md5(text.encode()).hexdigest()


def safe_html(html):
    if not html:
        return
    transforms = api.portal.get_tool("portal_transforms")
    data = transforms.convertTo(target_mimetype="text/x-html-safe", orig=html)
    output = data.getData()
    return output


def batch_results(iterable, batch_size):
    return list(chunked(iterable, batch_size, strict=False))


def can_edit_content(context):
    """True if the current user may modify `context` right now: they must
    have the "Modify portal content" permission, AND the object must not be
    locked (plone.locking) by another user.

    Used to gate the htmx/inline-edit affordances (title, section text body)
    which write straight to the ZODB with no intermediate edit form of their
    own, so - unlike the standard @@edit form - they never get a chance to
    show the usual "locked by X" warning and let the editor decide: without
    this check, a second editor could silently overwrite whatever the lock
    owner is doing.
    """
    # Inline edition (title + section text body) is disabled for now - not
    # ready for production yet. Uncomment the block below to re-enable it.
    return False
    # if not api.user.has_permission("Modify portal content", obj=context):
    #     return False
    # lockable = ILockable(context, None)
    # if lockable is None:
    #     # plone.locking behavior not enabled on this content type
    #     return True
    # return lockable.can_safely_unlock()


def release_lock(context):
    """Release the current user's own edit lock on `context`, if any.

    Called right after an inline-edit write (@@savetitle, @@savetext) so the
    section becomes editable by someone else again as soon as this editor
    blurs the field, instead of waiting out plone.locking's timeout.

    Must only be called after `can_edit_content()` already confirmed the
    lock (if any) belongs to the current user - `ILockable.unlock()` does
    not check ownership itself, it would happily steal anyone's stealable
    lock.
    """
    lockable = ILockable(context, None)
    if lockable is not None:
        lockable.unlock()


def reindexParent(obj, event=None):
    parent = aq_parent(obj)
    if parent is not None:
        # in some cases (ex: relation breaking), we do not get the object in
        # its acquisition chain
        parent.reindexObject()


def get_default_content_id(obj):
    if IPloneSiteRoot.providedBy(obj) or ILanguageRootFolder.providedBy(obj):
        # Plone / LRF default page
        item_id = get_default_page(obj)
        return item_id and item_id or ""
    elif IFolder.providedBy(obj):
        # Our folder default page
        item = obj.get_default_item()
        return item and item.getId or ""


def get_scale_url(context, request, fieldname, scale_name, orientation=""):
    if orientation:
        m = re.match(r"(portrait|paysage|carre)_(\w+)", scale_name)
        if m:
            # remove existing orientation (if any) from scale name
            scale_name = m.group(2)
    scale_name = "_".join(filter(None, [orientation, scale_name]))
    if IDexterityContent.providedBy(context):
        # get scale url on an object
        image_field = getattr(context, fieldname, None)
        if image_field and getattr(image_field, "contentType", "") == "image/svg+xml":
            # SVG images cannot be scaled by PIL — return the original file URL
            modified_hash = hash_md5(context.ModificationDate())
            return f"{context.absolute_url()}/@@images/{fieldname}?cache_key={modified_hash}"
        if not scale_name:
            # return the full image
            modified_hash = hash_md5(context.ModificationDate())
            return f"{context.absolute_url()}/@@images/{fieldname}/?cache_key={modified_hash}"
        images_view = queryMultiAdapter((context, request), name="images")
        if images_view is None:
            return ""
        scale = images_view.scale(fieldname, scale_name)
        if scale is None:
            return ""
        return scale.url
    else:
        # get scale url on a brain
        # In this case, we need a modification hash to handle croppings, because
        # catalog does not handle them correctly.
        # See https://github.com/collective/plone.app.imagecropping/issues/129
        brain = context
        if fieldname == "image" and not brain.has_leadimage:
            return ""
        modification_date = brain.ModificationDate
        if callable(modification_date):
            # brain in content listing for example
            modification_date = modification_date()
        modified_hash = hash_md5(modification_date)
        url = f"{brain.getURL()}/@@images/{fieldname}/{scale_name}?cache_key={modified_hash}"
        return url


def get_plausible_vars():
    env_plausible_url = os.getenv("SMARTWEB_PLAUSIBLE_URL", "")
    env_plausible_site = os.getenv("SMARTWEB_PLAUSIBLE_SITE", "")
    env_plausible_token = os.getenv("SMARTWEB_PLAUSIBLE_TOKEN", "")

    plausible_url = (
        env_plausible_url
        if (env_plausible_url and env_plausible_url != "")
        else api.portal.get_registry_record("smartweb.plausible_url")
    )
    plausible_site = (
        env_plausible_site
        if (env_plausible_site and env_plausible_site != "")
        else api.portal.get_registry_record("smartweb.plausible_site")
    )
    plausible_token = (
        env_plausible_token
        if (env_plausible_token and env_plausible_token != "")
        else api.portal.get_registry_record("smartweb.plausible_token")
    )
    if all([plausible_site, plausible_url, plausible_token]):
        plausible_vars = {
            "plausible_url": plausible_url,
            "plausible_site": plausible_site,
            "plausible_token": plausible_token,
        }
        return plausible_vars
    else:
        return None


def get_value_from_registry(key):
    val = api.portal.get_registry_record(key)
    return val


def get_iadeliberation_url_from_registry():
    iadeliberation_url = api.portal.get_registry_record("smartweb.iadeliberations_url")
    return iadeliberation_url


def get_iadeliberation_institution_from_registry():
    iadeliberation_institution = api.portal.get_registry_record(
        "smartweb.iadeliberations_institution"
    )
    return iadeliberation_institution


def get_iadeliberation_json(url):
    iadeliberation_user = api.portal.get_registry_record(
        "smartweb.iadeliberations_api_username"
    )
    iadeliberation_pwd = api.portal.get_registry_record(
        "smartweb.iadeliberation_api_password"
    )
    usrPass = f"{iadeliberation_user}:{iadeliberation_pwd}".encode("utf-8")
    b64Val = base64.b64encode(usrPass)
    json = get_json(url, auth=f"Basic {b64Val.decode('utf-8')}", timeout=20)

    return json


def get_timestamped_publications_json(section):
    """Ask iA.Delib for the publications that a timestamped publications
    section shows to visitors"""
    if not section.related_timestamped_publications:
        # No publication selected (the edit form then stores None): there is
        # nothing to ask iA.Delib, the section shows only its title
        return {"items": []}
    iadeliberation_institution = get_iadeliberation_institution_from_registry()
    max_items = section.nb_results_by_batch * section.max_nb_batches
    selected_item = "&UID=".join(section.related_timestamped_publications)
    modified_hash = hash_md5(str(section.modification_date))
    params = [
        selected_item,
        "portal_type=Publication",
        "fullobjects=y",
        "metadata_fields=UID",
        "metadata_fields=id",
        "review_state=published",
        "sort_on=sortable_title",
        "metadata_fields=modified",
        "metadata_fields=effective",
        f"cache_key={modified_hash}",
        f"sort_limit={max_items}",
    ]
    url = "{}/@search?UID={}".format(iadeliberation_institution, "&".join(params))
    return remove_cache_key(get_iadeliberation_json(url))


def get_iaideabox_json(url):
    user = api.portal.get_registry_record("smartweb.iaideabox_api_username")
    pwd = api.portal.get_registry_record("smartweb.iaideabox_api_password")
    usrPass = f"{user}:{pwd}".encode("utf-8")
    b64Val = base64.b64encode(usrPass)
    json = get_json(url, auth=f"Basic {b64Val.decode('utf-8')}", timeout=20)
    return json


def get_basic_auth_json(url, user, pwd):
    usrPass = f"{user}:{pwd}".encode("utf-8")
    b64Val = base64.b64encode(usrPass)
    json = get_json(url, auth=f"Basic {b64Val.decode('utf-8')}", timeout=20)
    return json


def is_valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return all([parsed.scheme in ("http", "https"), parsed.netloc])
    except Exception:
        return False


def get_ts_api_url(service="wcs"):
    url_ts = get_value_from_registry("smartweb.url_ts")
    if url_ts is None:
        return None
    if not is_valid_url(url_ts):
        return None
    parsed_url = urlparse(url_ts)
    if "wcs" in service:
        new_netloc = parsed_url.netloc.replace(
            ".guichet-citoyen.be", "-formulaires.guichet-citoyen.be"
        )
    api_url = urlunparse(parsed_url._replace(netloc=new_netloc, path="/api"))
    return api_url


def remove_cache_key(json_data: dict) -> dict:
    pattern = re.compile(r"&cache_key=[a-f0-9]{32}")
    if json_data is None:
        return json_data
    if "@id" in json_data and isinstance(json_data["@id"], str):
        json_data["@id"] = pattern.sub("", json_data["@id"])

    # Nested keys inside 'batching'
    if "batching" in json_data and isinstance(json_data["batching"], dict):
        for key in ["@id", "first", "last", "next"]:
            if key in json_data["batching"] and isinstance(
                json_data["batching"][key], str
            ):
                json_data["batching"][key] = pattern.sub("", json_data["batching"][key])

    return json_data


def populate_procedure_button_text():
    """Populate the procedure_button_text in the control panel registry."""
    registry = getUtility(IRegistry)
    # if not registry.get("smartweb.procedure_button_text", None):
    #     logger.info("Populating smartweb.procedure_button_text in registry")
    registry["smartweb.procedure_button_text"] = [
        {
            "label_id": "label-1",
            "label_fr": "Effectuer cette démarche en ligne",
            "label_nl": "Voltooi deze procedure online",
            "label_de": "Diese Prozedur online abschließen",
            "label_en": "Complete this procedure online",
        },
        {
            "label_id": "label-2",
            "label_fr": "Postuler",
            "label_nl": "Solliciteren",
            "label_de": "Bewerben",
            "label_en": "Apply",
        },
    ]


def taxonomy_fields():
    """Field name and utility of every collective.taxonomy taxonomy.

    The field name is also the name of the catalog index. Names are rebuilt the
    way collective.taxonomy builds them itself (see
    collective/taxonomy/collectionfilter.py), so a taxonomy created through the
    web is covered without a hardcoded list that would drift.
    """
    site = getSite()
    if site is None:
        return []
    sm = site.getSiteManager()
    fields = []
    for _name, utility in sm.getUtilitiesFor(ITaxonomy):
        behavior = sm.queryUtility(IBehavior, name=utility.getGeneratedName())
        if behavior is None:
            continue
        prefix = getattr(behavior, "field_prefix", "") or ""
        fields.append(("{0}{1}".format(prefix, utility.getShortName()), utility))
    return fields


def term_labels(utility, language):
    """Label of each term of a taxonomy in `language`, by term identifier.

    The label of a child term includes its parents, as
    ``ITaxonomy.translate`` gives it ("Parent » Child"). We read the stored
    data and not ``translate``: ``translate`` uses ``inverted_data``, which is
    cached on the commit time of the data. In the transaction that renames a
    term, ``translate`` still gives the old label.
    """
    if language not in utility.data:
        # as ITaxonomy.translate does, fall back on another language
        language = utility.default_language
        if language not in utility.data:
            language = next(iter(utility.data), None)
    tree = utility.data.get(language)
    if tree is None:
        return {}
    version = utility.version.get(language) if utility.version is not None else 2
    separator = PATH_SEPARATOR if version == 2 else LEGACY_PATH_SEPARATOR
    return {
        identifier: path[1:].replace(separator, PRETTY_PATH_SEPARATOR)
        for path, identifier in tree.items()
    }


def all_term_labels():
    """Labels of all terms of all taxonomies, in all languages"""
    return {
        field_name: {
            language: term_labels(utility, language) for language in utility.data
        }
        for field_name, utility in taxonomy_fields()
    }


def changed_terms(before, after):
    """Identifiers of the terms whose label changed, by taxonomy field name.

    `before` and `after` come from ``all_term_labels``. A renamed term, a term
    whose parent was renamed and a removed term all change their label.
    """
    changed = {}
    for field_name in set(before) | set(after):
        old = before.get(field_name, {})
        new = after.get(field_name, {})
        identifiers = set()
        for language in set(old) | set(new):
            old_labels = old.get(language, {})
            new_labels = new.get(language, {})
            identifiers.update(
                identifier
                for identifier in set(old_labels) | set(new_labels)
                if old_labels.get(identifier) != new_labels.get(identifier)
            )
        if identifiers:
            changed[field_name] = identifiers
    return changed


def reindex_searchable_text(field_name, identifiers):
    """Reindex SearchableText of the objects that have one of `identifiers`.

    The SearchableText of an object contains the labels of its taxonomy terms
    (see indexers.SmartwebIndexableObjectWrapper). When a label changes, the
    objects must be reindexed to get the new label.
    """
    catalog = api.portal.get_tool("portal_catalog")
    brains = catalog.unrestrictedSearchResults(**{field_name: list(identifiers)})
    for brain in brains:
        try:
            obj = brain._unrestrictedGetObject()
        except (AttributeError, KeyError):
            # a catalog entry whose object no longer exists
            logger.warning("Could not reindex missing object %s", brain.getPath())
            continue
        obj.reindexObject(idxs=["SearchableText"])
    logger.info(
        "Reindexed SearchableText of %s objects for taxonomy %s",
        len(brains),
        field_name,
    )


@contextmanager
def reindexing_changed_terms():
    """Reindex the objects whose taxonomy labels change in the block"""
    before = all_term_labels()
    yield
    for field_name, identifiers in changed_terms(before, all_term_labels()).items():
        reindex_searchable_text(field_name, identifiers)
