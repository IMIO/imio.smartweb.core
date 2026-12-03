# -*- coding: utf-8 -*-

from datetime import date
from imio.smartweb.common.utils import is_log_active
from imio.smartweb.core.config import EVENTS_URL
from imio.smartweb.core.contents.rest.base import BaseEndpoint
from imio.smartweb.core.contents.rest.base import BaseService
from imio.smartweb.core.utils import get_card_category
from imio.smartweb.core.utils import hash_md5
from plone.restapi.interfaces import IExpandableElement
from zope.component import adapter
from zope.interface import implementer
from zope.interface import Interface

import logging

logger = logging.getLogger("imio.smartweb.core")


class BaseEventsEndpoint(BaseEndpoint):
    def __init__(
        self,
        context,
        request,
        fullobjects=0,
        batch_size=0,
        sort_on=None,
        sort_order=None,
    ):
        self.fullobjects = fullobjects
        super(BaseEventsEndpoint, self).__init__(
            context,
            request,
            fullobjects=fullobjects,
            batch_size=batch_size,
            sort_on=sort_on,
            sort_order=sort_order,
        )

    def __call__(self):
        results = super(BaseEventsEndpoint, self).__call__() or {}
        if not results or not results.get("items"):
            return results
        orientation = self.context.orientation
        show_categories_or_topics = self.context.show_categories_or_topics
        for result in results["items"]:
            # Without fullobjects, category and topics are bare tokens: the
            # card label is resolved here, where vocabularies are available.
            result["card_category"] = get_card_category(
                result, show_categories_or_topics
            )
            modified_hash = hash_md5(result["modified"])
            if result.get("image"):
                self.convert_cached_image_scales(
                    result, modified_hash, orientation=orientation
                )
            for sub_content in result.get("items", []):
                if sub_content["@type"] != "Image":
                    continue
                self.convert_cached_image_scales(
                    sub_content, modified_hash, "image", ["preview"], ""
                )
        return results

    @property
    def query_url(self):
        params = [
            "selected_agendas={}".format(self.context.selected_agenda),
            "metadata_fields=title_nl",
            "metadata_fields=title_en",
            "metadata_fields=title_de",
            "metadata_fields=title_fr",
            "metadata_fields=description",
            "metadata_fields=description_nl",
            "metadata_fields=description_en",
            "metadata_fields=description_de",
            "metadata_fields=description_fr",
            "metadata_fields=latitude",
            "metadata_fields=longitude",
            "metadata_fields=city",
            "metadata_fields=number",
            "metadata_fields=street",
            "metadata_fields=zipcode",
            "metadata_fields=complement",
            "metadata_fields=country",
            "metadata_fields=contact_name",
            "metadata_fields=contact_phone",
            "metadata_fields=contact_email",
            "metadata_fields=event_type",
            "metadata_fields=event_url",
            "metadata_fields=video_url",
            "metadata_fields=facebook",
            "metadata_fields=instagram",
            "metadata_fields=twitter",
            "metadata_fields=free_entry",
            "metadata_fields=online_participation",
            "metadata_fields=open_end",
            "metadata_fields=topics",
            "metadata_fields=category",
            "metadata_fields=category_title",
            "metadata_fields=local_category",
            "metadata_fields=iam",
            "metadata_fields=usefull_container_id",
            "metadata_fields=usefull_container_title",
            "metadata_fields=whole_day",
            "metadata_fields=created",
            "metadata_fields=effective",
            "metadata_fields=modified",
            "metadata_fields=start",
            "metadata_fields=end",
            "metadata_fields=first_end",
            "metadata_fields=first_start",
            "metadata_fields=expires",
            "metadata_fields=exclude_from_nav",
            "metadata_fields=container_uid",
            "metadata_fields=image_caption",
            "metadata_fields=has_leadimage",
            "metadata_fields=UID",
            "metadata_fields=language",
            "fullobjects={}".format(self.fullobjects),
        ]
        if self.batch_size == 0:
            params.append("b_size={}".format(self.context.nb_results))
        else:
            params.append("b_size={}".format(self.batch_size))
        if self.context.selected_event_types is not None:
            for event_type in self.context.selected_event_types:
                params.append(f"event_type={event_type}")
        # The date scope is normally sent by the React front (Events.jsx).
        # For every other caller (sitemap, seo_html, forwarders) fall back to
        # the view's own scope: without it the remote returns every event ever
        # published, oldest first. Guard on the key, not the value —
        # construct_query_string() re-injects every form param and only dedupes
        # identical pairs, so a differing value would be sent twice.
        if "event_dates.range" not in self.request.form:
            only_past = getattr(self.context, "only_past_events", False)
            params.append("event_dates.range={}".format("max" if only_past else "min"))
            # the event_dates index needs the paired pivot date
            params.append("event_dates.query={}".format(date.today().isoformat()))
        params += self.sort_params("event_dates")
        params = self.construct_query_string(params)
        url = f"{EVENTS_URL}/{self.remote_endpoint}?{params}"
        if is_log_active():
            logger.info(f"Agenda query_url : {url}")
        return url


@implementer(IExpandableElement)
@adapter(Interface, Interface)
class EventsEndpoint(BaseEventsEndpoint):
    remote_endpoint = "@events"


@implementer(IExpandableElement)
@adapter(Interface, Interface)
class EventsFiltersEndpoint(BaseEventsEndpoint):
    remote_endpoint = "@search-filters"


class EventsEndpointGet(BaseService):
    def reply(self):
        return EventsEndpoint(self.context, self.request)()

    def reply_for_given_object(
        self,
        obj,
        request,
        fullobjects=0,
        batch_size=0,
        sort_on=None,
        sort_order=None,
    ):
        return EventsEndpoint(
            obj,
            request,
            fullobjects=fullobjects,
            batch_size=batch_size,
            sort_on=sort_on,
            sort_order=sort_order,
        )()


class EventsFiltersEndpointGet(BaseService):
    def reply(self):
        return EventsFiltersEndpoint(self.context, self.request)()
