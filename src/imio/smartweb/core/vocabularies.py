# -*- coding: utf-8 -*-

from collective.taxonomy.interfaces import ITaxonomy
from datetime import date
from imio.smartweb.common.indexers import breadcrumb
from imio.smartweb.common.utils import get_vocabulary
from imio.smartweb.core.config import DIRECTORY_URL, EVENTS_URL, NEWS_URL
from imio.smartweb.core.contents import IPages
from imio.smartweb.core.contents.pages.procedure.utils import sign_url
from imio.smartweb.core.interfaces import IImportInProgress
from imio.smartweb.core.interfaces import ISmartwebIcon
from imio.smartweb.core.utils import concat_voca_term
from imio.smartweb.core.utils import concat_voca_title
from imio.smartweb.core.utils import get_categories
from imio.smartweb.core.utils import get_iadeliberation_url_from_registry
from imio.smartweb.core.utils import get_ts_api_url
from imio.smartweb.core.utils import get_value_from_registry
from imio.smartweb.core.utils import get_iadeliberation_json
from imio.smartweb.core.utils import get_basic_auth_json
from imio.smartweb.core.utils import get_json
from imio.smartweb.core.utils import get_wca_token
from imio.smartweb.locales import SmartwebMessageFactory as _
from plone import api
from plone.app.contenttypes.interfaces import ICollection
from plone.app.vocabularies.catalog import StaticCatalogVocabulary
from plone.app.vocabularies.types import ReallyUserFriendlyTypesVocabulary
from plone.dexterity.interfaces import IDexterityContent
from plone.memoize import ram
from plone.registry.interfaces import IRegistry
from time import time
from z3c.formwidget.query.interfaces import IQuerySource
from zExceptions import NotFound
from zope.component import getUtility
from zope.component.hooks import getSite
from zope.globalrequest import getRequest
from zope.i18n import translate
from zope.interface import implementer
from zope.schema.interfaces import IVocabularyFactory
from zope.schema.vocabulary import SimpleTerm
from zope.schema.vocabulary import SimpleVocabulary

import json
import os
import requests
import unicodedata


class IconsVocabularyFactory:
    def __call__(self, context=None):
        site = getSite()
        language = api.portal.get_current_language(context=context)
        icon_prefix = "smartweb.icon."
        registry = getUtility(IRegistry)
        icons = []
        for record in registry.records.values():
            if record.interfaceName != ISmartwebIcon.__identifier__:
                continue
            name = record.__name__.replace(icon_prefix, "")
            icon_url = record.value
            try:
                site.unrestrictedTraverse(icon_url)
            except NotFound:
                # if icons folder is overridden through portal_resources, some
                # icons may be missing. Ignore them.
                continue
            icons.append(
                {
                    "title": translate(record.field.title, target_language=language),
                    "name": name,
                }
            )
        icons.sort(key=lambda k: k["title"])
        terms = [
            SimpleTerm(value=i["name"], token=i["name"], title=i["title"])
            for i in icons
        ]
        return SimpleVocabulary(terms)


IconsVocabulary = IconsVocabularyFactory()


class ControlPanelIconsVocabularyFactory:
    def __call__(self, context=None):
        rows = getUtility(IRegistry).get("smartweb.svg_icon_preview_rows", []) or []
        icons = []
        seen = set()
        for row in rows:
            icon_name = (row.get("icon_name") or "").strip()
            svg_file = (row.get("svg_file") or "").strip()
            if not icon_name or not svg_file or icon_name in seen:
                continue
            seen.add(icon_name)
            icons.append(icon_name)
        terms = [
            SimpleTerm(value=icon_name, token=icon_name, title=icon_name)
            for icon_name in sorted(icons)
        ]
        return SimpleVocabulary(terms)


ControlPanelIconsVocabulary = ControlPanelIconsVocabularyFactory()


class RemoteCampaignsVocabularyFactory:
    def __call__(self, context=None):
        # combo_api = api.portal.get_registry_record("smartweb.url_combo_api")
        wcs_api = get_ts_api_url("wcs")
        user = api.portal.get_registry_record("smartweb.iaideabox_api_username")
        pwd = api.portal.get_registry_record("smartweb.iaideabox_api_password")
        url = f"{wcs_api}/cards/imio-ideabox-campagne/list?full=on"
        try:
            json_campaigns = get_basic_auth_json(url, user, pwd)
            return SimpleVocabulary(
                [
                    SimpleTerm(
                        value=elem["id"],
                        token=elem["id"],
                        title=elem["fields"]["titre"],
                    )
                    for elem in json_campaigns.get("data")
                ]
            )
        except Exception:
            return SimpleVocabulary([])


RemoteCampaignsVocabulary = RemoteCampaignsVocabularyFactory()


class ProceduresVocabulary(SimpleVocabulary):
    """E-guichet procedures, searchable by the AjaxSelectWidget of procedure_ts."""

    def search(self, query):
        """All the procedures until 3 characters are typed, then the procedures
        whose title contains the query (case and accents ignored)."""
        query = _norm(query)
        if len(query) < 3:
            return list(self)
        return [term for term in self if query in _norm(term.title)]


def _procedures_cachekey(method, wcs_api):
    return (wcs_api, time() // (5 * 60))


@ram.cache(_procedures_cachekey)
def _get_procedures(wcs_api):
    """(url, title) of the e-guichet procedures, cached 5 minutes. Raises when the
    e-guichet does not answer: a failure is not cached."""
    # sample : "https://olln-formulaires.guichet-citoyen.be/api/formdefs/"
    url = f"{wcs_api}/formdefs/"
    # sample : "568DGess2x8j8twv7x2Y2MApjn789xfG7jM27r399q4xSD27Jz"
    key = get_value_from_registry("smartweb.secret_key_api")
    response = requests.get(sign_url(url, key, "ia.smartweb"), timeout=10)
    response.raise_for_status()
    return tuple(
        (elem["url"], elem["title"])
        for elem in json.loads(response.text).get("data", [])
    )


class RemoteProceduresVocabularyFactory:
    def __call__(self, context=None):
        wcs_api = get_ts_api_url("wcs")
        if not wcs_api:
            return SimpleVocabulary([])
        try:
            procedures = _get_procedures(wcs_api)
        except requests.RequestException:
            return SimpleVocabulary([])
        return ProceduresVocabulary(
            [SimpleTerm(value=url, title=title) for url, title in procedures]
        )


RemoteProceduresVocabulary = RemoteProceduresVocabularyFactory()


class CurrentFolderPagesVocabularyFactory:
    def __call__(self, context=None):
        brains = api.content.find(
            context=context,
            depth=1,
            object_provides=[IPages, ICollection],
            sort_on="sortable_title",
        )
        brains = [
            b
            for b in brains
            if b.portal_type not in ["imio.smartweb.Footer", "imio.smartweb.HeroBanner"]
        ]
        terms = [SimpleTerm(value=b.UID, token=b.UID, title=b.Title) for b in brains]
        return SimpleVocabulary(terms)


CurrentFolderPagesVocabulary = CurrentFolderPagesVocabularyFactory()


class CategoriesDisplayVocabularyFactory:
    def __call__(self, context=None):
        values = [
            ("category", _("Category")),
            ("topic", _("Topic")),
            ("none", _("None")),
        ]
        terms = [
            SimpleVocabulary.createTerm(value[0], value[0], value[1])
            for value in values
        ]
        return SimpleVocabulary(terms)


CategoriesDisplayVocabulary = CategoriesDisplayVocabularyFactory()


class BootstrapCSSVocabularyFactory:
    def __call__(self, context=None):
        # NOTE: always return all 6 terms, regardless of `section_alignment`.
        # The restriction to full/half width when aligned with the text
        # sections container is enforced client-side (both edit.js and the
        # htmx toolbar JS toggle hidden/disabled on the existing <option>
        # elements) and server-side (SectionView.save_alignment /
        # subscriber._enforce_text_alignment_width). Filtering the vocabulary
        # itself would remove the other options from the rendered markup
        # entirely, so JS would have nothing to restore when switching back
        # to "main" alignment.
        bootstrap_css = [
            ("col-sm-3", _("Quarter of width")),
            ("col-sm-4", _("Third of width")),
            ("col-sm-6", _("Half of width")),
            ("col-sm-8", _("Two third of width")),
            ("col-sm-9", _("Three quarter of width")),
            ("col-sm-12", _("Full width")),
        ]
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in bootstrap_css]
        return SimpleVocabulary(terms)


BootstrapCSSVocabulary = BootstrapCSSVocabularyFactory()


class SectionAlignmentVocabularyFactory:
    def __call__(self, context=None):
        section_alignment = [
            ("main", _("Align with main container")),
            ("text", _("Align with text sections container (760px)")),
        ]
        terms = [
            SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in section_alignment
        ]
        return SimpleVocabulary(terms)


SectionAlignmentVocabulary = SectionAlignmentVocabularyFactory()


class OrientationVocabularyFactory:
    def __call__(self, context=None):
        values = [
            ("paysage", _("Paysage")),
            ("portrait", _("Portrait")),
            ("carre", _("Carre")),
        ]
        terms = [
            SimpleVocabulary.createTerm(value[0], value[0], value[1])
            for value in values
        ]
        return SimpleVocabulary(terms)


OrientationVocabulary = OrientationVocabularyFactory()


class SubsiteDisplayModeVocabularyFactory:
    def __call__(self, context=None):
        display_mode = [
            ("title", _("Title")),
            ("logo", _("Logo")),
            ("logo_title", _("Logo and title")),
        ]
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in display_mode]
        return SimpleVocabulary(terms)


SubsiteDisplayModeVocabulary = SubsiteDisplayModeVocabularyFactory()


class PermissiveVocabulary(SimpleVocabulary):
    """Vocabulary that accepts any value — used during content import to bypass
    remote vocabulary validation when the remote service is unavailable or not
    yet populated.
    """

    def __contains__(self, value):
        return True

    def getTerm(self, value):
        return SimpleTerm(value=value, token=str(value), title=str(value))

    def getTermByToken(self, token):
        return self.getTerm(token)


def _remote_contacts_cachekey(method, self, entity_uid, generation):
    if generation is None:
        # old directory, or no answer: keep the contacts 60 seconds
        return (entity_uid, None, time() // 60)
    return (entity_uid, generation)


class RemoteContactsVocabularyFactory:

    def _generation(self, entity_uid):
        """Generation of the contacts of the entity in the directory. It changes
        when a contact of the entity changes. None if the directory does not
        give it."""
        url = f"{DIRECTORY_URL}/@search_generation?selected_entities={entity_uid}"
        data = get_json(url, None, 2)
        if data is None:
            return None
        return data.get("generation")

    @ram.cache(_remote_contacts_cachekey)
    def _fetch(self, entity_uid, generation):
        params = [
            "portal_type=imio.directory.Contact",
            "selected_entities={}".format(entity_uid),
            "sort_on=breadcrumb",
            "b_size=1000000",
            "metadata_fields=UID",
            "metadata_fields=breadcrumb",
        ]
        if generation is not None:
            # a new url when the contacts change: Varnish cannot give old results
            # (the directory ignores cache_key)
            params.append("cache_key={}".format(generation))
        url = "{}/@search?{}".format(DIRECTORY_URL, "&".join(params))
        json_contacts = get_json(url, None, 12)
        if json_contacts is None or len(json_contacts.get("items", [])) == 0:
            return SimpleVocabulary([])
        return SimpleVocabulary(
            [
                SimpleTerm(value=elem["UID"], title=elem["breadcrumb"])
                for elem in json_contacts.get("items")
            ]
        )

    def __call__(self, context=None):
        request = getRequest()
        if IImportInProgress.providedBy(request):
            return PermissiveVocabulary([])
        entity_uid = api.portal.get_registry_record("smartweb.directory_entity_uid")
        return self._fetch(entity_uid, self._generation(entity_uid))


RemoteContactsVocabulary = RemoteContactsVocabularyFactory()


def get_entities_vocabulary(portal_type, base_url):
    params = [
        "portal_type={}".format(portal_type),
        "sort_on=sortable_title",
        "b_size=1000000",
        "metadata_fields=UID",
    ]
    url = "{}/@search?{}".format(base_url, "&".join(params))
    json_entities = get_json(url)
    if json_entities is None or len(json_entities.get("items", [])) == 0:
        return SimpleVocabulary([])
    return SimpleVocabulary(
        [
            SimpleTerm(value=elem["UID"], title=elem["title"])
            for elem in json_entities.get("items")
        ]
    )


# MOVE TO IMIO.SMARTWEB.COMMON 1.2.55
# class RemoteDirectoryEntitiesVocabularyFactory:
#     def __call__(self, context=None):
#         return get_entities_vocabulary("imio.directory.Entity", DIRECTORY_URL)


# RemoteDirectoryEntitiesVocabulary = RemoteDirectoryEntitiesVocabularyFactory()


class RemoteEventsEntitiesVocabularyFactory:
    def __call__(self, context=None):
        return get_entities_vocabulary("imio.events.Entity", EVENTS_URL)


RemoteEventsEntitiesVocabulary = RemoteEventsEntitiesVocabularyFactory()


class RemoteNewsEntitiesVocabularyFactory:
    def __call__(self, context=None):
        return get_entities_vocabulary("imio.news.Entity", NEWS_URL)


RemoteNewsEntitiesVocabulary = RemoteNewsEntitiesVocabularyFactory()


def content_container_vocabulary(entity_uid, portal_type, base_url):
    """Gets containers of events / news"""
    url = "{}/@search?UID={}".format(base_url, entity_uid)
    entity_json = get_json(url)
    entity_url = entity_json.get("items")[0].get("@id")
    params = [
        "portal_type={}".format(portal_type),
        "sort_on=sortable_title",
        "b_size=1000000",
        "metadata_fields=UID",
    ]
    url = "{}/@search?{}".format(entity_url, "&".join(params))
    json_folders = get_json(url)
    if json_folders is None or len(json_folders.get("items", [])) == 0:
        return SimpleVocabulary([])
    return SimpleVocabulary(
        [
            SimpleTerm(value=elem["UID"], token=elem["UID"], title=elem["title"])
            for elem in json_folders.get("items")
        ]
    )


class RemoteAgendasVocabularyFactory:
    def __call__(self, context=None):
        entity_uid = api.portal.get_registry_record("smartweb.events_entity_uid")
        return content_container_vocabulary(
            entity_uid, "imio.events.Agenda", EVENTS_URL
        )


RemoteAgendasVocabulary = RemoteAgendasVocabularyFactory()


class RemoteNewsFoldersVocabularyFactory:
    def __call__(self, context=None):
        entity_uid = api.portal.get_registry_record("smartweb.news_entity_uid")
        return content_container_vocabulary(
            entity_uid, "imio.news.NewsFolder", NEWS_URL
        )


RemoteNewsFoldersVocabulary = RemoteNewsFoldersVocabularyFactory()


class AlignmentVocabularyFactory:
    def __call__(self, context=None):
        alignment = [
            ("left", _("Left")),
            ("right", _("Right")),
            ("bottom", _("Bottom")),
            ("top", _("Top")),
        ]
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in alignment]
        return SimpleVocabulary(terms)


AlignmentVocabulary = AlignmentVocabularyFactory()


class ImageSizeVocabularyFactory:
    def __call__(self, context=None):
        image_size = [
            ("affiche", _("Full width")),
            # ("affiche", _("Half page")),  # unique values only (see WEB-3934)
            ("vignette", _("Third page")),
        ]
        _("Half page")  # don't throw away term translation
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in image_size]
        return SimpleVocabulary(terms)


ImageSizeVocabulary = ImageSizeVocabularyFactory()


class SectionTextScaleVocabularyFactory:
    def __call__(self, context=None):
        scales_text = [
            ("section_text", _("Standard (760px)")),
            ("section_text_container", _("Container (1296px)")),
            ("section_text_viewport", _("Viewport (1920px)")),
        ]
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in scales_text]
        return SimpleVocabulary(terms)


SectionTextScaleVocabulary = SectionTextScaleVocabularyFactory()


class DirectoryViewsVocabularyFactory(object):
    def __call__(self, context=None):
        if IDexterityContent.providedBy(context):
            context = api.portal.get_navigation_root(context)
        else:
            context = api.portal.get()
        brains = api.content.find(
            context=context, portal_type="imio.smartweb.DirectoryView"
        )
        terms = [
            SimpleTerm(value=b.UID, token=b.UID, title=breadcrumb(b.getObject()))
            for b in brains
        ]
        return SimpleVocabulary(terms)


DirectoryViewsVocabulary = DirectoryViewsVocabularyFactory()


class EventsViewsVocabularyFactory(object):
    def __call__(self, context=None):
        if IDexterityContent.providedBy(context):
            context = api.portal.get_navigation_root(context)
        else:
            context = api.portal.get()
        brains = api.content.find(
            context=context, portal_type="imio.smartweb.EventsView"
        )
        terms = [
            SimpleTerm(value=b.UID, token=b.UID, title=breadcrumb(b.getObject()))
            for b in brains
        ]
        return SimpleVocabulary(terms)


EventsViewsVocabulary = EventsViewsVocabularyFactory()


class NewsViewsVocabularyFactory(object):
    def __call__(self, context=None):
        if IDexterityContent.providedBy(context):
            context = api.portal.get_navigation_root(context)
        else:
            context = api.portal.get()
        brains = api.content.find(context=context, portal_type="imio.smartweb.NewsView")
        terms = [
            SimpleTerm(value=b.UID, token=b.UID, title=breadcrumb(b.getObject()))
            for b in brains
        ]
        return SimpleVocabulary(terms)


NewsViewsVocabulary = NewsViewsVocabularyFactory()


class NewsViewsSiteVocabularyFactory(object):
    # Site-wide lookup, no navigation-root path filter.
    # Needed so a SectionNews inside a minisite (INavigationRoot) can
    # reference a NewsView located outside the minisite.
    def __call__(self, context=None):
        return StaticCatalogVocabulary({"portal_type": "imio.smartweb.NewsView"})


NewsViewsSiteVocabulary = NewsViewsSiteVocabularyFactory()


class EventsViewsSiteVocabularyFactory(object):
    # See NewsViewsSiteVocabularyFactory.
    def __call__(self, context=None):
        return StaticCatalogVocabulary({"portal_type": "imio.smartweb.EventsView"})


EventsViewsSiteVocabulary = EventsViewsSiteVocabularyFactory()


class CategoryAndTopicsVocabularyFactory:
    def __call__(self, context=None):
        categories_taxo = get_categories()
        language = api.portal.get_current_language(context=context)
        categories_voca = categories_taxo.makeVocabulary(language).inv_data

        topics_voca_factory = getUtility(
            IVocabularyFactory, "imio.smartweb.vocabulary.Topics"
        )
        topics_voca = topics_voca_factory(context)

        terms = []

        for cat in categories_voca:
            for topic in topics_voca:
                term = SimpleTerm(
                    value=concat_voca_term(cat, topic.value),
                    token=concat_voca_term(cat, topic.token),
                    title=concat_voca_title(
                        categories_voca[cat],
                        translate(topic.title, target_language=language),
                    ),
                )
                terms.append(term)

            terms.append(
                SimpleTerm(
                    value=cat,
                    token=cat,
                    title=categories_voca[cat],
                )
            )
        return SimpleVocabulary(terms)


CategoryAndTopicsVocabulary = CategoryAndTopicsVocabularyFactory()


class FilteredCategoryAndTopicsVocabularyFactory:
    def __call__(self, context=None):
        voca_registry = api.portal.get_registry_record(
            name="smartweb.category_and_topics_vocabulary"
        )
        terms = []
        if voca_registry is not None:
            terms = [
                SimpleTerm(value=r, token=r, title=voca_registry[r])
                for r in voca_registry
            ]

        return SimpleVocabulary(terms)


FilteredCategoryAndTopicsVocabulary = FilteredCategoryAndTopicsVocabularyFactory()


class DirectoryCategoriesVocabularyFactory:
    def __call__(self, context=None):
        client_id = os.environ.get("SSO_APPS_CLIENT_ID", "imio-apps-smartweb")
        client_secret = os.environ.get("SSO_APPS_CLIENT_SECRET", "")
        auth = get_wca_token(client_id, client_secret)
        url = f"{DIRECTORY_URL}/@vocabularies/collective.taxonomy.contact_category?b_size=1000000"
        categories_json = get_json(url, auth=auth)
        if categories_json is None or len(categories_json.get("items", [])) == 0:
            return SimpleVocabulary([])
        return SimpleVocabulary(
            [
                SimpleTerm(
                    value=elem["token"], token=elem["token"], title=elem["title"]
                )
                for elem in categories_json.get("items")
            ]
        )


DirectoryCategoriesVocabulary = DirectoryCategoriesVocabularyFactory()


class EventsTypesVocabularyFactory:
    @ram.cache(lambda *args: time() // (60 * 60))
    def __call__(self, context=None):
        client_id = os.environ.get("SSO_APPS_CLIENT_ID", "imio-apps-smartweb")
        client_secret = os.environ.get("SSO_APPS_CLIENT_SECRET", "")
        auth = get_wca_token(client_id, client_secret)
        url = f"{EVENTS_URL}/@vocabularies/imio.events.vocabulary.EventTypes"
        eventstypes_json = get_json(url, auth=auth)
        if eventstypes_json is None or len(eventstypes_json.get("items", [])) == 0:
            return SimpleVocabulary([])
        return SimpleVocabulary(
            [
                SimpleTerm(
                    value=elem["token"], token=elem["token"], title=elem["title"]
                )
                for elem in eventstypes_json.get("items")
            ]
        )


EventsTypesVocabulary = EventsTypesVocabularyFactory()


class EventsFromEntityVocabularyFactory:
    def __call__(self, context=None):
        remote_agendas_vocabulary = get_vocabulary(
            "imio.smartweb.vocabulary.RemoteAgendas"
        )
        selected_agendas = [
            f"selected_agendas={term.value}" for term in remote_agendas_vocabulary
        ]
        selected_agendas = "&".join(selected_agendas)
        today = date.today().isoformat()
        params = [
            selected_agendas,
            "portal_type=imio.events.Event",
            "review_state=published",
            "metadata_fields=category_title",
            "metadata_fields=topics",
            "metadata_fields=start",
            "metadata_fields=end",
            "metadata_fields=has_leadimage",
            "metadata_fields=breadcrumb",
            "metadata_fields=UID",
            f"event_dates.query={today}",
            "event_dates.range=min",
            "b_size=1000000",
        ]
        # Keep default @search endpoint. Don't use @events endpoint.
        url = "{}/@search?{}".format(EVENTS_URL, "&".join(params))
        json_events = get_json(url)
        if json_events is None or len(json_events.get("items", [])) == 0:
            return SimpleVocabulary([])
        return SimpleVocabulary(
            [
                SimpleTerm(value=elem["UID"], title=elem["breadcrumb"])
                for elem in json_events.get("items")
            ]
        )


EventsFromEntityVocabulary = EventsFromEntityVocabularyFactory()


class NewsItemsFromEntityVocabularyFactory:
    def __call__(self, context=None):
        remote_newsfolders_vocabulary = get_vocabulary(
            "imio.smartweb.vocabulary.RemoteNewsFolders"
        )
        selected_newsfolders = [
            f"selected_news_folders={term.value}"
            for term in remote_newsfolders_vocabulary
        ]
        selected_newsfolders = "&".join(selected_newsfolders)
        params = [
            selected_newsfolders,
            "portal_type=imio.news.NewsItem",
            "review_state=published",
            "metadata_fields=category_title",
            "metadata_fields=topics",
            "metadata_fields=has_leadimage",
            "metadata_fields=breadcrumb",
            "metadata_fields=UID",
            "b_size=1000000",
        ]
        url = "{}/@search?{}".format(NEWS_URL, "&".join(params))
        json_newsitems = get_json(url)
        if json_newsitems is None or len(json_newsitems.get("items", [])) == 0:
            return SimpleVocabulary([])
        return SimpleVocabulary(
            [
                SimpleTerm(value=elem["UID"], title=elem["breadcrumb"])
                for elem in json_newsitems.get("items")
            ]
        )


NewsItemsFromEntityVocabulary = NewsItemsFromEntityVocabularyFactory()


class AvailableInstanceBehaviorsVocabularyFactory:
    def __call__(self, context=None):
        sm = getSite().getSiteManager()
        utilities = sm.getUtilitiesFor(ITaxonomy)
        # getGeneratedName is the behavior name.
        return SimpleVocabulary(
            [
                SimpleTerm(value=utility.getGeneratedName(), title=utility.title)
                for utility_name, utility in utilities
                if utility.getShortName() not in ["procedure_category", "page_category"]
            ]
        )


AvailableInstanceBehaviorsVocabulary = AvailableInstanceBehaviorsVocabularyFactory()


class GalleryModeVocabularyFactory:
    def __call__(self, context=None):
        values = [
            ("gallery", _("Gallery")),
            ("carousel", _("Carousel")),
        ]
        terms = [
            SimpleVocabulary.createTerm(value[0], value[0], value[1])
            for value in values
        ]
        return SimpleVocabulary(terms)


GalleryModeVocabulary = GalleryModeVocabularyFactory()


class SendInBlueButtonPosVocabularyFactory:
    def __call__(self, context=None):
        bootstrap_css = [
            ("button_bottom", _("Bottom")),
            ("button_right", _("Right")),
        ]
        terms = [SimpleTerm(value=t[0], token=t[0], title=t[1]) for t in bootstrap_css]
        return SimpleVocabulary(terms)


SendInBlueButtonPosVocabulary = SendInBlueButtonPosVocabularyFactory()


class RemoteIADeliberationsInstitutionsVocabularyFactory:
    def __call__(self, context=None):
        iadeliberation_url = get_iadeliberation_url_from_registry()
        # What a devilish request... Get institutions from deliberations. Come on !
        url = f"{iadeliberation_url}/@search?portal_type=Institution&metadata_fields=UID&sort_on=sortable_title&b_size=666"
        try:
            json_institutions = get_iadeliberation_json(url)
            return SimpleVocabulary(
                [
                    SimpleTerm(
                        value=elem["@id"], token=elem["@id"], title=elem["title"]
                    )
                    for elem in json_institutions.get("items")
                ]
            )
        except Exception:
            return SimpleVocabulary([])


RemoteIADeliberationsInstitutionsVocabulary = (
    RemoteIADeliberationsInstitutionsVocabularyFactory()
)


def _norm(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


@implementer(IQuerySource)
class RemotePublicationsSource(SimpleVocabulary):
    """Queryable source for AjaxSelectWidget (Use search(query))."""

    def __init__(self, base_url: str):
        super().__init__([])
        self.base_url = base_url.rstrip("/")
        self._cache_items = None  # cache “full list”
        self._title_cache = {}  # uid to title

    def _fetch_all_items(self):
        if self._cache_items is not None:
            return self._cache_items
        items = []
        b_start, b_size = 0, 200
        while True:
            url = (
                f"{self.base_url}/@search"
                f"?portal_type=Publication"
                f"&review_state=published"
                f"&metadata_fields=UID"
                f"&metadata_fields=id"
                f"&metadata_fields=title"
                f"&sort_on=sortable_title"
                f"&b_start={b_start}&b_size={b_size}"
            )
            try:
                data = get_iadeliberation_json(url) or {}
            except Exception:
                data = {}
            page = data.get("items", []) or []
            items.extend(page)
            total = data.get("items_total", len(items))
            b_start += len(page)
            if not page or len(items) >= total:
                break
        self._cache_items = items
        return items

    def _fetch_title_by_uid(self, uid: str) -> str | None:
        if not uid:
            return None
        if uid in self._title_cache:
            return self._title_cache[uid]
        url = (
            f"{self.base_url}/@search"
            f"?UID={uid}"
            f"&metadata_fields=title"
            f"&b_size=1"
        )
        try:
            data = get_iadeliberation_json(url) or {}
        except Exception:
            data = {}
        items = data.get("items") or []
        title = (items[0].get("title") if items else None) or uid
        self._title_cache[uid] = title
        return title

    # z3c.formwidget.query / @@getVocabulary
    def search(self, query):
        q = _norm(query)

        # use case 1: No input yet → show an initial page of items
        if not q:
            items = self._fetch_all_items()[:50]  # prends les 50 premiers
            results = []
            for i in items:
                uid = i["UID"]
                title = i.get("title") or i.get("id") or uid
                self._title_cache[uid] = title
                results.append(SimpleTerm(value=uid, token=uid, title=title))
            return results

        # use case 2: Start filtering once at least 2 characters are entered
        if len(q) < 2:
            return []

        # use case 3 : Normal filtering logic
        results = []
        for i in self._fetch_all_items():
            title = i.get("title") or i.get("id") or ""
            nt = _norm(title)
            if q not in nt:
                continue
            uid = i["UID"]
            self._title_cache[uid] = title
            results.append(SimpleTerm(value=uid, token=uid, title=title))

        # use case 4: Search all token anywhere in the title
        # Search all token anywhere in the title
        # tokens = q.split()
        # results = []
        # for i in self._fetch_all_items():
        #     title = i.get("title") or i.get("id") or ""
        #     nt = _norm(title)
        #     if all(tok in nt for tok in tokens):
        #         uid = i["UID"]
        #         self._title_cache[uid] = title
        #         results.append(SimpleTerm(value=uid, token=uid, title=title))
        return results[:50]

    def getTerm(self, value):
        title = self._fetch_title_by_uid(value) or str(value)
        return SimpleTerm(value=value, token=value, title=title)

    def getTermByToken(self, token):
        return self.getTerm(token)

    def __contains__(self, value):
        return True


@implementer(IVocabularyFactory)
class RemoteIADeliberationsPublicationsVocabularyFactory:

    def __call__(self, context=None):
        base = get_value_from_registry("smartweb.iadeliberations_institution")
        return RemotePublicationsSource(base)


RemoteIADeliberationsPublicationsVocabulary = (
    RemoteIADeliberationsPublicationsVocabularyFactory()
)


class ProcedureButtonLabelVocabularyFactory:

    def extract_labels(self, rows, current_language="fr"):
        result = {}
        key_name = f"label_{current_language}"
        for row in rows:
            label_id = row.get("label_id")
            label_value = row.get(key_name)
            if label_id and label_value:
                result[label_id] = label_value
        return result

    def __call__(self, context=None):
        language = api.portal.get_current_language(context=context)
        rows = api.portal.get_registry_record("smartweb.procedure_button_text")
        labels = self.extract_labels(rows, current_language=language)
        terms = [
            SimpleTerm(value=key, token=key, title=value)
            for key, value in labels.items()
        ]
        return SimpleVocabulary(terms)


ProcedureButtonLabelVocabulary = ProcedureButtonLabelVocabularyFactory()


class SmartwebTypesVocabularyFactory(ReallyUserFriendlyTypesVocabulary):

    hidden_types = [
        "Document",
        "Event",
        "Folder",
        "Link",
        "News Item",
        "imio.smartweb.SectionSendinblue",
    ]

    def __call__(self, context):
        """filtering collections types"""
        vocab = super().__call__(context)
        return [term for term in vocab if term.value not in self.hidden_types]


SmartwebTypesVocabulary = SmartwebTypesVocabularyFactory()
