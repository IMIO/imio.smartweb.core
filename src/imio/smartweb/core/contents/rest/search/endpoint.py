# -*- coding: utf-8 -*-

from datetime import datetime
from imio.smartweb.common.utils import is_log_active
from imio.smartweb.core.config import DIRECTORY_URL
from imio.smartweb.core.config import EVENTS_URL
from imio.smartweb.core.config import NEWS_URL
from imio.smartweb.core.utils import hash_md5
from plone import api
from plone.app.layout.navigation.interfaces import INavigationRoot
from plone.memoize import ram
from plone.observability.spans import start_span
from plone.restapi.interfaces import IJSONSummarySerializerMetadata
from plone.restapi.search.handler import SearchHandler
from plone.restapi.search.utils import unflatten_dotted_dict
from plone.restapi.services import Service
from time import time
from zope.interface import implementer

import logging

logger = logging.getLogger("imio.smartweb.core")


def _cache_key(func, navigation_root):
    uid_method = getattr(navigation_root, "UID", None)
    uid = uid_method and uid_method() or "PloneSite"
    return (uid, time() // (5 * 60))


@ram.cache(_cache_key)
def get_news_views(navigation_root):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(
            context=navigation_root, portal_type="imio.smartweb.NewsView"
        )
        # Can be improved by using index
        return {b.getObject().selected_news_folder: b.getURL() for b in brains}


@ram.cache(_cache_key)
def get_events_views(navigation_root):
    with api.env.adopt_user(username="admin"):
        brains = api.content.find(
            context=navigation_root, portal_type="imio.smartweb.EventsView"
        )
        # Can be improved by using index
        return {b.getObject().selected_agenda: b.getURL() for b in brains}


def get_navigation_root(context):
    """Return given context navigation root"""
    if INavigationRoot.providedBy(context):
        return context
    else:
        for item in context.aq_chain:
            if INavigationRoot.providedBy(item):
                return item


def get_site_agenda_uids(context):
    """Agenda UIDs of every EventsView in the context's navigation root.

    This is the same agenda scope the unified search uses, so a request
    forwarded "for the whole site" returns the same events as the site.
    """
    navigation_root = get_navigation_root(context)
    if navigation_root is None:
        if is_log_active():
            logger.info("======== get_site_agenda_uids =========")
            logger.info(
                f"no navigation root for context {context!r}; empty agenda scope"
            )
        return []
    events_views = get_events_views(navigation_root)
    agenda_uids = [uid for uid in events_views.keys() if uid and uid != "default"]
    if is_log_active():
        logger.info("======== get_site_agenda_uids =========")
        logger.info(f"navigation root : {navigation_root.absolute_url()}")
        logger.info(f"EventsView agendas (uid -> url) : {events_views}")
        logger.info(f"site agenda scope ({len(agenda_uids)}) : {agenda_uids}")
    return agenda_uids


def get_default_view_url(view_type):
    record = api.portal.get_registry_record(
        "smartweb.default_{0}_view".format(view_type), default=None
    )
    if not record:
        return ""
    with api.env.adopt_user(username="admin"):
        obj = api.content.get(UID=record)
        if not obj:
            return ""
        return obj.absolute_url()


def get_default_events_view():
    """The site's default events view object (registry ``smartweb.default_events_view``).

    Reusing this view lets the events forwarder build its request to the
    authentic source exactly like the site does — same agenda cascade
    (``selected_agenda`` + ``populating_agendas``), event types, metadata fields
    and response processing. Returns None when no default events view is set.
    """
    record = api.portal.get_registry_record(
        "smartweb.default_events_view", default=None
    )
    if not record:
        if is_log_active():
            logger.info("======== get_default_events_view =========")
            logger.info("no smartweb.default_events_view configured")
        return None
    with api.env.adopt_user(username="admin"):
        view = api.content.get(UID=record)
    if is_log_active():
        logger.info("======== get_default_events_view =========")
        logger.info(f"default events view UID : {record}")
        view_url = view.absolute_url() if view is not None else None
        logger.info(f"default events view : {view_url}")
    return view


def get_views_mapping(navigation_root):
    news = get_news_views(navigation_root)
    news["default"] = get_default_view_url("news")

    events = get_events_views(navigation_root)
    events["default"] = get_default_view_url("events")

    # Directory is a special usecase, since there is no selected entity
    # the global entity must be used
    default_directory_view = get_default_view_url("directory")
    directory_entity_uid = api.portal.get_registry_record(
        "smartweb.directory_entity_uid"
    )
    directory = {
        directory_entity_uid: default_directory_view,
        "default": default_directory_view,
    }

    mapping = {
        "imio.news.NewsItem": news,
        "imio.events.Event": events,
        "imio.directory.Contact": directory,
    }
    return mapping


@implementer(IJSONSummarySerializerMetadata)
class SolrCoresSummarySerializerMetadata:
    """Summary fields of the authentic sources Solr cores.

    Since plone.restapi 9.15.7, the summary serializer drops the
    ``metadata_fields`` that are not columns of the local catalog. These fields
    are columns of the authentic sources catalogs only, so they must be
    declared here to stay in the ``@search`` results.
    """

    def non_metadata_attributes(self):
        return {
            "container_uid",
            "path_string",
            "taxonomy_contact_category",
            "title_de",
            "title_en",
            "title_nl",
            "description_de",
            "description_en",
            "description_nl",
        }


class SearchGet(Service):
    def reply(self):
        query = self.request.form.copy()
        query = unflatten_dotted_dict(query)
        return ExtendedSearchHandler(self.context, self.request).search(query)


def searched_core(query):
    """The core a query searches: the site, an authentic source or other.

    ``_core`` comes from the request: a span attribute takes bounded values."""
    core = query.get("_core")
    if core is None:
        return "site"
    return core if core in ("directory", "events", "news") else "other"


class ExtendedSearchHandler(SearchHandler):
    def search(self, query):
        attributes = {"smartweb.search.core": searched_core(query)}
        with start_span("smartweb.search", attributes):
            return self._search(query)

    def _search(self, query):
        if "_core" not in query and "use_site_search_settings" not in query:
            # Use site search settings by default only for current site search
            query["use_site_search_settings"] = True
        if "use_solr" not in query:
            query["use_solr"] = True  # enforce use of SolR by default
        if "_core" in query:
            language = api.portal.get_current_language(context=self.context)
            parameters = self._core_query(query["_core"], language=language)
            del query["_core"]
            if parameters:
                if "metadata_fields" in query:
                    parameters["metadata_fields"] = self._update_metadata_fields(
                        query["metadata_fields"],
                        parameters["metadata_fields"],
                    )
                self.request.form["metadata_fields"] = parameters["metadata_fields"]
                query.update(parameters)
                if language != "fr" and "SearchableText" in query:
                    basesearch = query["SearchableText"]
                    query[f"SearchableText_{language}"] = {
                        "query": [basesearch, f"{basesearch}*"],
                        "operator": "or",
                    }
                    del query["SearchableText"]
        result = super(ExtendedSearchHandler, self).search(query)
        if "core" in query:
            return self._adapt_result(result, query["core"], language=language)
        return result

    def _get_source_url(self, path, core):
        base_urls = {
            "directory": DIRECTORY_URL,
            "news": NEWS_URL,
            "events": EVENTS_URL,
        }
        return "{0}/{1}".format(base_urls.get(core, ""), "/".join(path.split("/")[2:]))

    def _adapt_result(self, result, core, language=None):
        """Transform result"""
        mapping = get_views_mapping(self._navigation_root)
        result["items"] = [
            self._adapt_result_values(i, mapping, core, language=language)
            for i in result["items"]
        ]
        return result

    def _adapt_result_values(self, item, mapping, core, language=None):
        """Ensure that url to external objects are adapted based on react views"""
        if item["@type"] not in mapping:
            return item
        if language is not None and language != "fr":
            for field in ("description", "title"):
                fname = f"{field}_{language}"
                if fname in item:
                    item[field] = item[fname]
                    del item[fname]
        type_mapping = mapping[item["@type"]]
        base_url = type_mapping.get(item.get("container_uid"), type_mapping["default"])
        item["_url"] = "{base}/content?u={item_uid}".format(
            base=base_url,
            item_uid=item["UID"],
        )
        item["_source_url"] = self._get_source_url(item["path_string"], core)
        modified_hash = hash_md5(item["modified"])
        item["image_url"] = (
            f'{item["_source_url"]}/@@images/image/paysage_vignette?cache_key={modified_hash}'
        )
        return item

    @property
    def _navigation_root(self):
        return get_navigation_root(self.context)

    def _update_metadata_fields(self, original, new):
        if isinstance(original, str):
            original = [original]
        return [*original, *[e for e in new if e not in original]]

    def _core_query(self, core, language=None):
        """Return core specific query parameters"""
        mapping = get_views_mapping(self._navigation_root)
        parameters = {
            "news": {
                "portal_type": ["imio.news.NewsItem"],
                "metadata_fields": [
                    "id",
                    "UID",
                    "container_uid",
                    "has_leadimage",
                    "path_string",
                    "modified",
                ],
                "selected_news_folders": {
                    "query": [
                        k
                        for k in mapping["imio.news.NewsItem"].keys()
                        if k != "default"
                    ],
                    "operator": "or",
                },
                "expires": {"query": datetime.now(), "range": "min"},
                "path": "",
            },
            "events": {
                "portal_type": ["imio.events.Event"],
                "metadata_fields": [
                    "id",
                    "UID",
                    "container_uid",
                    "has_leadimage",
                    "path_string",
                    "modified",
                ],
                "selected_agendas": {
                    "query": get_site_agenda_uids(self.context),
                    "operator": "or",
                },
                "event_dates": {"query": datetime.now().date(), "range": "min"},
                "expires": {"query": datetime.now(), "range": "min"},
                "path": "",
            },
            "directory": {
                "portal_type": ["imio.directory.Contact"],
                "metadata_fields": [
                    "id",
                    "UID",
                    "container_uid",
                    "has_leadimage",
                    "path_string",
                    "modified",
                ],
                "selected_entities": {
                    "query": [
                        k
                        for k in mapping["imio.directory.Contact"].keys()
                        if k != "default"
                    ],
                    "operator": "or",
                },
                "expires": {"query": datetime.now(), "range": "min"},
                "path": "",
            },
        }.get(core)

        required_fields = {
            "news": "selected_news_folders",
            "events": "selected_agendas",
            "directory": "selected_entities",
        }

        if parameters:
            parameters["core"] = api.portal.get_registry_record(
                "smartweb.{0}_solr_core".format(core)
            )
            required_field = required_fields[core]
            if not parameters.get(required_field)["query"]:
                # This avoid having unwanted results if no view was created
                parameters[required_field] = ["None"]
            if language is not None and language != "fr":
                parameters["metadata_fields"].extend(
                    [f"title_{language}", f"description_{language}"]
                )
                parameters[f"translated_in_{language}"] = True
        return parameters
