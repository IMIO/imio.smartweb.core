# -*- coding: utf-8 -*-

from base64 import b64encode
from freezegun import freeze_time
from imio.smartweb.core import config
from imio.smartweb.core.behaviors.categorization import ICategoryDisplay
from imio.smartweb.core.contents.rest.base import BaseEndpoint
from imio.smartweb.core.contents.rest.directory.endpoint import DirectoryEndpoint
from imio.smartweb.core.contents.rest.directory.endpoint import DirectoryFiltersEndpoint
from imio.smartweb.core.contents.rest.events.endpoint import EventsEndpoint
from imio.smartweb.core.contents.rest.news.endpoint import NewsEndpoint
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_ACCEPTANCE_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import FakeResponse
from imio.smartweb.core.tests.utils import get_json
from imio.smartweb.core.tests.utils import make_named_image
from imio.smartweb.core.utils import get_card_category
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.app.testing import TEST_USER_PASSWORD
from plone.namedfile.file import NamedBlobImage
from plone.restapi.testing import RelativeSession
from unittest.mock import MagicMock
from unittest.mock import patch
from urllib.parse import urlparse
from urllib.parse import parse_qs
from zope.component import queryMultiAdapter
from zope.event import notify
from zope.publisher.browser import TestRequest
from ZPublisher.pubevents import PubStart

import json
import requests_mock
import transaction

# Get full string when string are too long in assertEqual errors
# __import__('sys').modules['unittest.util']._MAX_LENGTH = 999999999


class SectionsFunctionalTest(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_ACCEPTANCE_TESTING

    def setUp(self):
        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        self.portal_url = self.portal.absolute_url()
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.json_rest_directory = get_json("resources/json_rest_directory.json")
        self.json_rest_events = get_json("resources/json_rest_events.json")
        self.json_used_iam_voc = get_json(
            "resources/json_used_iam_vocabularies_jobseeker_tourist.json"
        )
        self.json_rest_news = get_json("resources/json_rest_news.json")
        self.api_session = RelativeSession(self.portal_url)
        self.api_session.headers.update({"Accept": "application/json"})

        self.rest_directory = api.content.create(
            container=self.portal,
            type="imio.smartweb.DirectoryView",
            title="directory view",
        )
        api.content.transition(self.rest_directory, "publish")

        self.rest_events = api.content.create(
            container=self.portal,
            type="imio.smartweb.EventsView",
            title="events view",
        )
        self.rest_events.selected_agenda = "64f4cbee9a394a018a951f6d94452914"
        self.rest_events.selected_event_types = ["event-driven"]
        api.content.transition(self.rest_events, "publish")

        self.rest_news = api.content.create(
            container=self.portal,
            type="imio.smartweb.NewsView",
            title="news view",
        )
        self.rest_news.selected_news_folder = "64f4cbee9a394a018a951f6d94452914"
        api.content.transition(self.rest_news, "publish")

        transaction.commit()

    def tearDown(self):
        self.api_session.close()

    def traverse(self, path="/plone", method="GET"):
        request = self.layer["request"]
        request.environ["PATH_INFO"] = path
        request.environ["PATH_TRANSLATED"] = path
        request.environ["HTTP_ACCEPT"] = "application/json"
        request.environ["REQUEST_METHOD"] = method
        request.other["ACTUAL_URL"] = ""
        request.other["URL"] = ""
        request.method = method
        request.form = {}
        auth = f"{TEST_USER_ID}:{TEST_USER_PASSWORD}"
        request._auth = "Basic %s" % b64encode(auth.encode("utf8")).decode("utf8")
        notify(PubStart(request))
        return request.traverse(path)

    @freeze_time("2021-09-14 8:00:00")
    def test_convert_cached_image_scales(self):
        endpoint = BaseEndpoint(self.portal, self.request)
        modified_hash = "78fd1bab198354b6877aed44e2ea0b4d"

        item = {"@id": "http://host.com/content", "image": {"scales": {}}}
        endpoint.convert_cached_image_scales(item, modified_hash)
        self.assertNotIn("image", item.keys())
        self.assertEqual(
            item["image_vignette_scale"],
            "http://host.com/content/@@images/image/paysage_vignette?cache_key=78fd1bab198354b6877aed44e2ea0b4d",
        )
        self.assertEqual(
            item["image_affiche_scale"],
            "http://host.com/content/@@images/image/paysage_affiche?cache_key=78fd1bab198354b6877aed44e2ea0b4d",
        )
        self.assertEqual(
            item["image_full_scale"],
            "http://host.com/content/@@images/image/?cache_key=78fd1bab198354b6877aed44e2ea0b4d",
        )

        item = {"@id": "http://host.com/content", "logo": {"scales": {}}}
        endpoint.convert_cached_image_scales(item, modified_hash, "logo", ["thumb"], "")
        self.assertNotIn("logo", item.keys())
        self.assertEqual(
            item["logo_thumb_scale"],
            "http://host.com/content/@@images/logo/thumb?cache_key=78fd1bab198354b6877aed44e2ea0b4d",
        )

        item = {
            "@id": "http://host.com/content",
            "image": {"scales": {}},
            "logo": {"scales": {}},
        }
        endpoint.convert_cached_image_scales(item, modified_hash, "logo", ["thumb"], "")
        self.assertEqual(len(item.keys()), 4)
        endpoint.convert_cached_image_scales(item, modified_hash)
        self.assertEqual(len(item.keys()), 6)

    def test_construct_query_string(self):
        request = TestRequest()
        endpoint = DirectoryEndpoint(self.portal, request)
        query = endpoint.construct_query_string([])
        self.assertEqual(query, "translated_in_en=1")

        query = endpoint.construct_query_string(["param=1", "param2=2"])
        self.assertEqual(query, "param=1&param2=2&translated_in_en=1")

        request = TestRequest(
            form={"taxonomy_contact_category": '("token")', "topics": "education"}
        )
        endpoint = DirectoryEndpoint(self.portal, request)
        query = endpoint.construct_query_string([])
        self.assertEqual(
            query,
            "taxonomy_contact_category=%28%22token%22%29&topics=education&translated_in_en=1",
        )

        request = TestRequest(
            form={
                "topics": "education",
                "metadata_fields": ["topics", "category"],
                "local_category": "Local & category",
            }
        )
        endpoint = DirectoryEndpoint(self.portal, request)
        query = endpoint.construct_query_string([])
        self.assertEqual(
            query,
            "topics=education&metadata_fields=topics&metadata_fields=category&local_category=Local+%26+category&translated_in_en=1",
        )

    @requests_mock.Mocker()
    def test_call_directory(self, m):
        # We don't want to make real request on authentic sources if some Mocks are missing
        rest_directory = api.content.create(
            container=self.portal,
            type="imio.smartweb.DirectoryView",
            title="My directory view",
        )
        # react additionnal fields request.
        request = TestRequest(
            form={
                "taxonomy_contact_category_for_filtering": ("token"),
                "topics": "education",
            }
        )
        endpoint = DirectoryEndpoint(rest_directory, request)
        url = endpoint.query_url
        self.assertEqual(
            url,
            "http://localhost:8080/Plone/@search?"
            "selected_entities=396907b3b1b04a97896b12cc792c77f8&"
            "portal_type=imio.directory.Contact&"
            "metadata_fields=facilities&"
            "metadata_fields=taxonomy_contact_category&"
            "metadata_fields=local_category&"
            "metadata_fields=topics&"
            "metadata_fields=has_leadimage&"
            "fullobjects=1&"
            "b_size=20&"
            "sort_on=sortable_title&"
            "taxonomy_contact_category_for_filtering=token&"
            "topics=education&"
            "translated_in_en=1",
        )
        m.get(url, text=json.dumps({}))
        call = endpoint()
        self.assertEqual(call, {})

        rest_directory.nb_results = 30
        url = endpoint.query_url
        self.assertNotIn("b_size=20", url)
        self.assertIn("b_size=30", url)

        json_contact_category_raw_mock = get_json(
            "resources/json_contact_category_raw_mock.json"
        )
        with patch(
            "imio.smartweb.core.vocabularies.get_wca_token", return_value="kamoulox"
        ):
            url = f"{config.DIRECTORY_URL}/@vocabularies/collective.taxonomy.contact_category"
            m.get(url, text=json.dumps(json_contact_category_raw_mock))

            rest_directory.selected_categories = ["hlsm9bijb1", "9kgcmrj4lu"]
            url = endpoint.query_url
            self.assertEqual(
                url,
                "http://localhost:8080/Plone/@search?"
                "selected_entities=396907b3b1b04a97896b12cc792c77f8&"
                "portal_type=imio.directory.Contact&"
                "metadata_fields=facilities&"
                "metadata_fields=taxonomy_contact_category&"
                "metadata_fields=local_category&"
                "metadata_fields=topics&"
                "metadata_fields=has_leadimage&"
                "fullobjects=1&"
                "b_size=30&"
                "taxonomy_contact_category.query=hlsm9bijb1&"
                "taxonomy_contact_category.query=9kgcmrj4lu&"
                "taxonomy_contact_category.operator=or&"
                "sort_on=sortable_title&"
                "taxonomy_contact_category_for_filtering=token&"
                "topics=education&"
                "translated_in_en=1",
            )

    @requests_mock.Mocker()
    def test_call_directory_filters(self, m):
        rest_directory = api.content.create(
            container=self.portal,
            type="imio.smartweb.DirectoryView",
            title="My directory view",
        )
        endpoint = DirectoryFiltersEndpoint(rest_directory, TestRequest())
        url = endpoint.query_url
        self.assertTrue(url.startswith("http://localhost:8080/Plone/@search-filters?"))
        self.assertIn("metadata_fields=local_category", url)

        local_category = [{"token": "Piscines", "title": "Piscines"}]
        m.get(url, text=json.dumps({"local_category": local_category}))
        self.assertEqual(endpoint()["local_category"], local_category)

    def test_render_rest_auth_sources(self):
        """og:tags on rest view"""

        auth_sources = [
            {"name": "annuaire", "content": self.rest_directory},
            {"name": "actualites", "content": self.rest_news},
            {"name": "agenda", "content": self.rest_events},
        ]
        for auth_source in auth_sources:
            view = queryMultiAdapter(
                (auth_source["content"], self.request), name="view"
            )
            self.assertEqual(view().count('<meta property="og:title"'), 1)
            self.assertIn(
                f'<meta property="og:title" content="{auth_source["content"].title}">',
                view(),
            )
            self.assertIn('<meta property="og:description" content="">', view())
            self.assertIn('<meta property="og:site_name" content="Plone site">', view())
            self.assertNotIn('<meta property="og:image" content="">', view())
            self.assertNotIn('<meta property="og:image:type" content="">', view())
            self.assertIn('<meta property="og:image:alt" content="">', view())
            self.assertNotIn('<meta property="og:image:width" content="">', view())
            self.assertNotIn('<meta property="og:image:height">', view())
            self.assertIn('<meta property="og:type" content="website">', view())

            auth_source["content"].description = "Kamoulox"
            auth_source["content"].image = NamedBlobImage(**make_named_image())
            view = queryMultiAdapter(
                (auth_source["content"], self.request), name="view"
            )
            self.assertIn('<meta property="og:description" content="Kamoulox">', view())
            pattern = r'<meta property="og:image" content="http://localhost:\d+/plone/{}/@@images/image/paysage_vignette\?cache_key=[a-zA-Z0-9]+">'.format(
                auth_source["content"].id
            )
            self.assertRegex(view(), pattern)
            self.assertIn('<meta property="og:image:type" content="image/png">', view())
            self.assertIn('<meta property="og:image:alt" content="">', view())
            self.assertIn('<meta property="og:image:width" content="400">', view())
            self.assertIn('<meta property="og:image:height" content="400">', view())

    @patch("imio.smartweb.core.viewlets.ogptags.get_json")
    def test_render_rest_auth_sources_item(self, mock_get_json):
        """og:tags on an item in a rest view"""

        auth_sources = [
            {"name": "annuaire", "content": self.rest_directory},
            {"name": "actualites", "content": self.rest_news},
            {"name": "agenda", "content": self.rest_events},
        ]
        for auth_source in auth_sources:
            mock_get_json.return_value = {
                "items": [
                    {
                        "title": "kamoulox",
                        "description": "kamoulox description",
                        "url": f'https://{auth_source["name"]}.preprod.imio.be/braine-l-alleud/d63d28c478bb4269b77e1ceae8410cc5',
                    }
                ]
            }
            UID = "3c436a800154449f84797fdb30561297"
            self.request.form["u"] = UID
            # viewlet = OgpTagsViewlet(self.portal, self.request, None, None)
            # viewlet.update()

            view = queryMultiAdapter(
                (auth_source["content"], self.request), name="view"
            )
            self.assertEqual(view().count('<meta property="og:title"'), 1)
            self.assertIn('<meta property="og:title" content="kamoulox">', view())
            self.assertIn(
                '<meta property="og:description" content="kamoulox description">',
                view(),
            )
            self.assertNotIn('<meta property="og:image"', view())
            self.assertNotIn('<meta property="og:image:type"', view())
            self.assertIn('<meta property="og:image:alt" content="">', view())
            self.assertNotIn('<meta property="og:image:width"', view())
            self.assertNotIn('<meta property="og:image:height"', view())
            default_scale = "paysage_vignette"
            mock_get_json.return_value["items"][0]["image"] = {
                "download": f'https://{auth_source["name"]}.preprod.imio.be/braine-lalleud/citoyens/d448b0c80f0e4c57819bf23e6281aa98/@@images/image-400-b963678cd2367410ceec02428ebe093e.jpg',
                "filename": "kamoulox.jpg",
                "content-type": "image/jpeg",
                "scales": {
                    default_scale: {
                        "width": "400",
                        "height": "400",
                    }
                },
            }
            view = queryMultiAdapter(
                (auth_source["content"], self.request), name="view"
            )
            self.assertIn(
                f'<meta property="og:image" content="https://{auth_source["name"]}.preprod.imio.be/braine-lalleud/citoyens/d448b0c80f0e4c57819bf23e6281aa98/@@images/image-400-b963678cd2367410ceec02428ebe093e.jpg">',
                view(),
            )
            self.assertIn(
                '<meta property="og:image:type" content="image/jpeg">', view()
            )
            self.assertIn('<meta property="og:image:alt" content="">', view())
            self.assertIn('<meta property="og:image:width" content="400">', view())
            self.assertIn('<meta property="og:image:height" content="400">', view())

    def test_rest_directory_results(self):
        params = {}
        react_view = "directory-view"
        referer_url = f"{self.portal_url}/{react_view}"
        with patch(
            "imio.smartweb.core.contents.rest.base.get_json",
            return_value=self.json_rest_directory,
        ) as mypatch:
            response = self.api_session.get(
                f"/{react_view}/@results",
                params=params,
                headers={"Referer": referer_url},
            )
            patch_url = mypatch.return_value.get("@id")
            patch_urlparsed = urlparse(patch_url)
            patch_directory = parse_qs(patch_urlparsed.query)
            response_url = response.json().get("@id")
            response_urlparsed = urlparse(response_url)
            response_directory = parse_qs(response_urlparsed.query)
            self.assertEqual(patch_directory, response_directory)

    @freeze_time("2021-11-15")
    def test_events_date_scope_defaults_to_the_view(self):
        # No React front here (sitemap, seo_html, forwarders), so the endpoint
        # falls back to the view's own scope. Without it the remote returns
        # every event ever published, including the past ones.
        self.rest_events.selected_agenda = "64f4cbee9a394a018a951f6d94452914"
        self.rest_events.only_past_events = True
        url = EventsEndpoint(self.rest_events, self.request).query_url
        self.assertIn("event_dates.range=max", url)
        self.assertIn("event_dates.query=2021-11-15", url)

    @freeze_time("2021-11-15")
    def test_events_date_scope_left_to_the_caller(self):
        # The React front sends its own range (a user-picked period, or "past
        # events"): the default must not stack on top of it, or the remote gets
        # two conflicting event_dates.range params.
        self.rest_events.selected_agenda = "64f4cbee9a394a018a951f6d94452914"
        self.request.form["event_dates.range"] = "max"
        self.request.form["event_dates.query"] = "2021-12-24"
        url = EventsEndpoint(self.rest_events, self.request).query_url
        self.assertEqual(url.count("event_dates.range="), 1)
        self.assertIn("event_dates.range=max", url)
        self.assertIn("event_dates.query=2021-12-24", url)

    @requests_mock.Mocker()
    @freeze_time("2021-11-15")
    def test_call_events(self, m):
        self.rest_events.selected_agenda = "64f4cbee9a394a018a951f6d94452914"
        self.rest_events.selected_event_types = ["event-driven"]
        endpoint = EventsEndpoint(self.rest_events, self.request)
        url = endpoint.query_url
        self.maxDiff = None

        self.assertEqual(
            url,
            "http://localhost:8080/Plone/@events?selected_agendas={}&"
            "metadata_fields=title_nl&"
            "metadata_fields=title_en&"
            "metadata_fields=title_de&"
            "metadata_fields=title_fr&"
            "metadata_fields=description&"
            "metadata_fields=description_nl&"
            "metadata_fields=description_en&"
            "metadata_fields=description_de&"
            "metadata_fields=description_fr&"
            "metadata_fields=latitude&"
            "metadata_fields=longitude&"
            "metadata_fields=city&"
            "metadata_fields=number&"
            "metadata_fields=street&"
            "metadata_fields=zipcode&"
            "metadata_fields=complement&"
            "metadata_fields=country&"
            "metadata_fields=contact_name&"
            "metadata_fields=contact_phone&"
            "metadata_fields=contact_email&"
            "metadata_fields=event_type&"
            "metadata_fields=event_url&"
            "metadata_fields=video_url&"
            "metadata_fields=facebook&"
            "metadata_fields=instagram&"
            "metadata_fields=twitter&"
            "metadata_fields=free_entry&"
            "metadata_fields=online_participation&"
            "metadata_fields=open_end&"
            "metadata_fields=topics&"
            "metadata_fields=category&"
            "metadata_fields=category_title&"
            "metadata_fields=local_category&"
            "metadata_fields=iam&"
            "metadata_fields=usefull_container_id&"
            "metadata_fields=usefull_container_title&"
            "metadata_fields=whole_day&"
            "metadata_fields=created&"
            "metadata_fields=effective&"
            "metadata_fields=modified&"
            "metadata_fields=start&"
            "metadata_fields=end&"
            "metadata_fields=first_end&"
            "metadata_fields=first_start&"
            "metadata_fields=expires&"
            "metadata_fields=exclude_from_nav&"
            "metadata_fields=container_uid&"
            "metadata_fields=image_caption&"
            "metadata_fields=has_leadimage&"
            "metadata_fields=UID&"
            "metadata_fields=language&"
            "fullobjects=0&"
            "b_size=20&"
            "event_type=event-driven&"
            # the view's own date scope, injected by BaseEventsEndpoint when
            # the caller (here: no React front) sends no event_dates filter
            "event_dates.range=min&"
            "event_dates.query=2021-11-15&"
            "sort_on=event_dates&"
            "translated_in_en=1".format(self.rest_events.selected_agenda),
        )
        m.get(url, text=json.dumps({}))
        call = endpoint()
        self.assertEqual(call, {})

        self.rest_events.nb_results = 30
        url = endpoint.query_url
        self.assertNotIn("b_size=20", url)
        self.assertIn("b_size=30", url)

    @requests_mock.Mocker()
    def test_events_card_category(self, m):
        # Without fullobjects, the agenda sends category and topics as bare
        # tokens: the endpoint resolves the label displayed on React cards.
        self.rest_events.selected_agenda = "64f4cbee9a394a018a951f6d94452914"
        endpoint = EventsEndpoint(self.rest_events, self.request)
        m.get(endpoint.query_url, text=json.dumps(self.json_rest_events))

        items = endpoint()["items"]
        self.assertEqual(items[0]["card_category"], "Local Category title")
        self.assertEqual(items[1]["card_category"], "Presse")

        self.rest_events.show_categories_or_topics = "topic"
        items = endpoint()["items"]
        self.assertEqual(items[0]["card_category"], "Education")
        self.assertEqual(items[1]["card_category"], "")

        # With fullobjects (detail view), topics are {token, title} dicts
        item = {"topics": [{"token": "education", "title": "Education"}]}
        self.assertEqual(get_card_category(item, "topic"), "Education")

        self.rest_events.show_categories_or_topics = "none"
        items = endpoint()["items"]
        self.assertEqual(items[0]["card_category"], "")

    def test_render_rest_events(self):
        view = queryMultiAdapter((self.rest_events, self.request), name="view")
        self.assertIn("<smartweb-events", view())

    @freeze_time("2021-11-15")
    def test_rest_events_results(self):
        react_view = "events-view"
        referer_url = f"{self.portal_url}/{react_view}"
        params = {}
        # mock get_json from where we import/use it
        with patch(
            "imio.smartweb.core.contents.rest.base.get_json",
            return_value=self.json_rest_events,
        ) as mypatch:
            patch_url = mypatch.return_value.get("@id")
            patch_urlparsed = urlparse(patch_url)
            patch_selected_agendas = parse_qs(patch_urlparsed.query)[
                "selected_agendas"
            ][0]
            response = self.api_session.get(
                f"/{react_view}/@results",
                params=params,
                headers={"Referer": referer_url},
            )
            response_url = response.json().get("@id")
            response_urlparsed = urlparse(response_url)
            response_selected_agendas = parse_qs(response_urlparsed.query)[
                "selected_agendas"
            ][0]
            self.assertEqual(patch_selected_agendas, response_selected_agendas)

    @requests_mock.Mocker()
    def test_call_news(self, m):
        with patch(
            "imio.smartweb.core.contents.rest.news.endpoint.BaseNewsEndpoint._get_news_folders_uids_and_title_from_entity",
            return_value=(
                ["64f4cbee9a394a018a951f6d94452914"],
                {"64f4cbee9a394a018a951f6d94452914": "News Folder title"},
            ),
        ):
            endpoint = NewsEndpoint(self.rest_news, self.request)
            url = endpoint.query_url
            self.maxDiff = None
            # UNDO CACHE
            # "entity_uid=7c69f9a738ec497c819725c55888ee32&"
            self.assertEqual(
                url,
                "http://localhost:8080/Plone/@search_newsitems?"
                "selected_news_folders={}&"
                "portal_type=imio.news.NewsItem&"
                "metadata_fields=category&"
                "metadata_fields=local_category&"
                "metadata_fields=container_uid&"
                "metadata_fields=topics&"
                "metadata_fields=has_leadimage&"
                "metadata_fields=UID&"
                "entity_uid=7c69f9a738ec497c819725c55888ee32&"
                "fullobjects=1&"
                "b_size=20&"
                "sort_on=effective&"
                "sort_order=descending&"
                "translated_in_en=1".format(self.rest_news.selected_news_folder),
            )
            m.get(url, text=json.dumps({}))
            call = endpoint()
            self.assertEqual(call, {})

            self.rest_news.nb_results = 30
            url = endpoint.query_url
            self.assertNotIn("b_size=20", url)
            self.assertIn("b_size=30", url)

    def test_render_rest_news(self):
        view = queryMultiAdapter((self.rest_news, self.request), name="view")
        self.assertIn("<smartweb-news", view())

    def test_rest_news_results(self):
        react_view = "news-view"
        referer_url = f"{self.portal_url}/{react_view}"
        params = {}
        with patch(
            "imio.smartweb.core.contents.rest.base.get_json",
            return_value=self.json_rest_news,
        ) as mypatch, patch(
            "imio.smartweb.core.contents.rest.news.endpoint.BaseNewsEndpoint._get_news_folders_uids_and_title_from_entity",
            return_value=(
                ["64f4cbee9a394a018a951f6d94452914"],
                {"64f4cbee9a394a018a951f6d94452914": "News Folder title"},
            ),
        ):
            response = self.api_session.get(
                f"/{react_view}/@results",
                params=params,
                headers={"Referer": referer_url},
            )
            patch_url = mypatch.return_value.get("@id")
            patch_urlparsed = urlparse(patch_url)
            patch_selected_news_folders = parse_qs(patch_urlparsed.query)[
                "selected_news_folders"
            ][0]
            response_url = response.json().get("@id")
            response_urlparsed = urlparse(response_url)
            response_selected_news_folders = parse_qs(response_urlparsed.query)[
                "selected_news_folders"
            ][0]
            self.assertEqual(
                patch_selected_news_folders, response_selected_news_folders
            )

    def test_display_map(self):
        self.rest_directory = api.content.create(
            container=self.portal,
            type="imio.smartweb.DirectoryView",
            title="directory view",
        )
        self.rest_directory.display_map = True
        view = queryMultiAdapter((self.rest_directory, self.request), name="view")
        self.assertIn('display-map="True"', view())

        self.rest_events = api.content.create(
            container=self.portal,
            type="imio.smartweb.EventsView",
            title="events view",
        )
        self.rest_events.display_map = True
        view = queryMultiAdapter((self.rest_events, self.request), name="view")
        self.assertIn('display-map="True"', view())

    def test_show_categories_or_topics(self):
        rest_events = api.content.create(
            container=self.portal,
            type="imio.smartweb.EventsView",
            title="events view",
        )
        view = queryMultiAdapter((rest_events, self.request), name="view")
        self.assertIn('show-categories-or-topics="category"', view())
        rest_events.show_categories_or_topics = "category"
        view = queryMultiAdapter((rest_events, self.request), name="view")
        self.assertIn('show-categories-or-topics="category"', view())
        rest_events.show_categories_or_topics = "topic"
        view = queryMultiAdapter((rest_events, self.request), name="view")
        self.assertIn('show-categories-or-topics="topic"', view())
        rest_events.show_categories_or_topics = "none"
        view = queryMultiAdapter((rest_events, self.request), name="view")
        self.assertIn('show-categories-or-topics="none"', view())
        rest_news = api.content.create(
            container=self.portal,
            type="imio.smartweb.NewsView",
            title="news view",
        )
        view = queryMultiAdapter((rest_news, self.request), name="view")
        self.assertIn('show-categories-or-topics="category"', view())
        rest_news.show_categories_or_topics = "category"
        view = queryMultiAdapter((rest_news, self.request), name="view")
        self.assertIn('show-categories-or-topics="category"', view())
        rest_news.show_categories_or_topics = "topic"
        view = queryMultiAdapter((rest_news, self.request), name="view")
        self.assertIn('show-categories-or-topics="topic"', view())
        rest_news.show_categories_or_topics = "none"
        view = queryMultiAdapter((rest_news, self.request), name="view")
        self.assertIn('show-categories-or-topics="none"', view())

    def test_show_categories_or_topics_none_is_valid(self):
        # The field is required: "None" needs a non-empty token, or the edit
        # form refuses it ("Required input is missing").
        field = ICategoryDisplay["show_categories_or_topics"].bind(self.rest_events)
        field.validate("none")

    @patch("imio.smartweb.core.rest.authentic_sources.requests.request")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_view_url")
    def test_request_forwarder(self, mock_view_url, mock_request):
        mock_view_url.return_value = "http://view-url"
        mock_request.return_value = FakeResponse(
            status_code=200,
            headers={
                "test-header": "True",
                "Content-Encoding": "gzip",
                "Connection": "keep-alive",
                "Keep-Alive": "timeout=5, max=200",
                "Transfer-Encoding": "chunked",
                "Proxy-Authenticate": 'Basic realm="Dev", charset="UTF-8"',
                "Proxy-Authorization": "Bearer kNTktNTA1My00YzLT1234",
                "TE": "trailers, deflate;q=0.5",
                "Trailer": "Server-Timing",
                "Upgrade": "foo/2",
            },
        )

        # traversal stack
        service = self.traverse("/plone/@news_request_forwarder/belleville/@search")
        self.assertListEqual(service.traversal_stack, ["belleville", "@search"])

        # enrich_response — direct unit tests
        # no UID → unchanged
        item = {"title": "No UID"}
        self.assertEqual(service.enrich_response(item), item)
        self.assertNotIn("smartweb_url", item)
        # UID, no title, no id → "content" fallback
        item = {"UID": "12345678"}
        service.enrich_response(item)
        self.assertEqual(item["smartweb_url"], "http://view-url/content?u=12345678")
        # UID, no title, id present → id used
        item = {"UID": "12345678", "id": "my-slug"}
        service.enrich_response(item)
        self.assertEqual(item["smartweb_url"], "http://view-url/my-slug?u=12345678")
        # UID + title → slugified title used
        item = {"UID": "12345678", "id": "my-slug", "title": "My News Title"}
        service.enrich_response(item)
        self.assertEqual(
            item["smartweb_url"], "http://view-url/my-news-title?u=12345678"
        )

        # add_missing_metadatas
        params = {}
        self.assertEqual(
            service.add_missing_metadatas(params), {"metadata_fields": ["id", "UID"]}
        )
        params = {"fullobjects": 1}
        self.assertEqual(service.add_missing_metadatas(params), params)
        params = {"metadata_fields": ["other", "UID"]}
        self.assertEqual(
            service.add_missing_metadatas(params),
            {"metadata_fields": ["other", "UID", "id"]},
        )
        params = {"metadata_fields": ["other", "id"]}
        self.assertEqual(
            service.add_missing_metadatas(params),
            {"metadata_fields": ["other", "id", "UID"]},
        )

        # reply
        service = self.traverse("/plone/@news_request_forwarder/belleville/@search")
        self.request._auth = "Bearer kamoulox"
        response = service.reply()
        mock_request.assert_called_with(
            "GET",
            "http://localhost:8080/Plone/belleville/@search",
            params={"metadata_fields": ["id", "UID"]},
            headers={"Accept": "application/json", "Authorization": "Bearer kamoulox"},
            json={},
            timeout=30,
        )
        self.assertEqual(response, {})
        self.assertEqual(self.request.response.status, 200)
        self.assertEqual(self.request.response.headers, {"test-header": "True"})

        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/", method="POST"
        )
        self.request._auth = "Bearer kamoulox"
        service.reply()
        mock_request.assert_called_with(
            "POST",
            "http://localhost:8080/Plone/belleville",
            params={},
            headers={"Accept": "application/json", "Authorization": "Bearer kamoulox"},
            json={},
            timeout=30,
        )

        # no-auth case: when _auth is absent, no Authorization header
        self.request._auth = ""
        service = self.traverse("/plone/@news_request_forwarder/belleville/@search")
        service.reply()
        mock_request.assert_called_with(
            "GET",
            "http://localhost:8080/Plone/belleville/@search",
            params={"metadata_fields": ["id", "UID"]},
            headers={"Accept": "application/json"},
            json={},
            timeout=30,
        )

        mock_request.side_effect = None
        mock_request.return_value = FakeResponse(status_code=204)
        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/", method="PATCH"
        )
        response = service.reply()
        self.assertEqual(response, "")
        self.assertEqual(self.request.response.status, 204)

        self.assertEqual(
            self.api_session.get("/@directory_request_forwarder/foo/bar").text, ""
        )
        self.assertEqual(
            self.api_session.get("/@events_request_forwarder/foo/bar").text, ""
        )
        self.assertEqual(
            self.api_session.get("/@news_request_forwarder/foo/bar").text, ""
        )

    @patch("imio.smartweb.core.rest.authentic_sources.requests.request")
    def test_request_forwarder_ok_shortcut(self, mock_request):
        for endpoint, service_name in (
            ("@directory_request_forwarder", "directory"),
            ("@events_request_forwarder", "events"),
            ("@news_request_forwarder", "news"),
        ):
            service = self.traverse(f"/plone/{endpoint}/ok")
            response = service.reply()
            self.assertEqual(response, {"status": "ok", "service": service_name})
            self.assertEqual(self.request.response.status, 200)
        mock_request.assert_not_called()

        # Non-GET methods still forward
        mock_request.return_value = FakeResponse(status_code=204)
        service = self.traverse("/plone/@directory_request_forwarder/ok", method="POST")
        service.reply()
        mock_request.assert_called_once()

    @patch("imio.smartweb.core.rest.authentic_sources.requests.request")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_view_url")
    def test_enrich_response(self, mock_view_url, mock_request):
        # POST responses go through the forward path (not the listing
        # delegation), so enrich_response is exercised on the forwarded object.
        mock_view_url.return_value = "http://view-url"
        self.request._auth = "Bearer kamoulox"

        # POST with UID + localized title → smartweb_url uses slugified localized title
        fake = FakeResponse(status_code=201, headers={})
        fake.text = json.dumps(
            {
                "@id": "https://events.example.be/belleville/citoyens/abc123",
                "UID": "abc123",
                "id": "abc123",
                "title": "My Event",
                "title_en": "My English Event",
            }
        )
        mock_request.return_value = fake
        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/", method="POST"
        )
        response = service.reply()
        self.assertEqual(
            response["smartweb_url"], "http://view-url/my-english-event?u=abc123"
        )

        # localized title is null → falls back to title field
        fake2 = FakeResponse(status_code=201, headers={})
        fake2.text = json.dumps(
            {
                "@id": "https://events.example.be/belleville/citoyens/def456",
                "UID": "def456",
                "id": "def456",
                "title": "Fallback Title",
                "title_en": None,
            }
        )
        mock_request.return_value = fake2
        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/", method="POST"
        )
        response = service.reply()
        self.assertEqual(
            response["smartweb_url"], "http://view-url/fallback-title?u=def456"
        )

        # no UID in response → enrich_response returns early, no smartweb_url added
        fake3 = FakeResponse(status_code=201, headers={})
        fake3.text = json.dumps({"title": "No UID Response"})
        mock_request.return_value = fake3
        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/", method="POST"
        )
        response = service.reply()
        self.assertNotIn("smartweb_url", response)

    @patch("imio.smartweb.core.rest.authentic_sources.get_json")
    @patch("imio.smartweb.core.rest.authentic_sources.EventsEndpoint")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_events_view")
    def test_events_forwarder_delegates_to_default_view(
        self, mock_view, mock_endpoint, mock_get_json
    ):
        default_view = MagicMock()
        default_view.only_past_events = False
        mock_view.return_value = default_view
        mock_endpoint.return_value.query_url = "http://remote/@events?scoped"
        mock_get_json.return_value = {"items": [], "items_total": 0}

        service = self.traverse("/plone/@events_request_forwarder/@events")
        self.request._auth = "Bearer tok"
        self.request.form["b_size"] = "2"
        self.request.form["sort_on"] = "created"
        self.request.form["sort_order"] = "descending"
        self.request.form["fullobjects"] = "y"
        service.reply()

        # EventsEndpoint built from the site's default view with caller paging
        args, kwargs = mock_endpoint.call_args
        self.assertEqual(args[0], default_view)
        self.assertEqual(kwargs.get("batch_size"), 2)
        # its query_url is fetched raw (skips image conversion), Bearer forwarded
        mock_get_json.assert_called_once_with(
            "http://remote/@events?scoped", auth="Bearer tok", timeout=20
        )
        # upcoming-only date scope injected (only_past_events False → "min")
        self.assertEqual(self.request.form["event_dates.range"], "min")
        # control params owned by the view's query are stripped so they don't
        # stack into conflicting duplicates (e.g. two "sort_on" → 500)
        for key in ("sort_on", "sort_order", "fullobjects", "b_size"):
            self.assertNotIn(key, self.request.form)

    @patch("imio.smartweb.core.rest.authentic_sources.get_json")
    @patch("imio.smartweb.core.rest.authentic_sources.EventsEndpoint")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_view_url")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_events_view")
    def test_events_forwarder_enriches_delegated_items(
        self, mock_view, mock_view_url, mock_endpoint, mock_get_json
    ):
        mock_view_url.return_value = "http://view-url"
        mock_view.return_value = MagicMock()
        mock_endpoint.return_value.query_url = "http://remote/@events?scoped"
        uid_hex = "cabd8ce824604529ad09d528459cc0a1"
        mock_get_json.return_value = {
            "@id": "https://events.example.be/belleville/@events?portal_type=x",
            "items": [
                {
                    "@id": "https://events.example.be/belleville/citoyens/item1",
                    "UID": "uid1",
                    "title": "First Event",
                    "title_en": "First English Event",
                },
                {
                    "@id": f"https://events.example.be/belleville/communal/{uid_hex}",
                    "title": "My Event",
                },
                {"@id": "https://events.example.be/belleville/an-entity"},
            ],
            "items_total": 3,
        }

        service = self.traverse("/plone/@events_request_forwarder/@events")
        response = service.reply()

        # container (query @id) is not enriched
        self.assertNotIn("smartweb_url", response)
        # item with an explicit UID → slug from the localized title
        self.assertEqual(
            response["items"][0]["smartweb_url"],
            "http://view-url/first-english-event?u=uid1",
        )
        # no UID key → recovered from the 32-hex @id segment, slug from title
        self.assertEqual(
            response["items"][1]["smartweb_url"],
            f"http://view-url/my-event?u={uid_hex}",
        )
        # non-UID @id segment (entity/folder) is left untouched
        self.assertNotIn("smartweb_url", response["items"][2])

    @patch("imio.smartweb.core.rest.authentic_sources.get_json")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_events_view")
    def test_events_forwarder_no_default_view_returns_empty(
        self, mock_view, mock_get_json
    ):
        mock_view.return_value = None

        service = self.traverse("/plone/@events_request_forwarder/@events")
        response = service.reply()

        mock_get_json.assert_not_called()
        self.assertEqual(response["items"], [])
        self.assertEqual(response["items_total"], 0)

    @patch("imio.smartweb.core.rest.authentic_sources.requests.request")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_events_view")
    def test_events_forwarder_single_object_not_delegated(
        self, mock_view, mock_request
    ):
        self.request._auth = "Bearer kamoulox"
        fake = FakeResponse(status_code=200, headers={})
        fake.text = json.dumps({"UID": "abc", "@id": "x"})
        mock_request.return_value = fake

        service = self.traverse(
            "/plone/@events_request_forwarder/belleville/abc123def456abc123def456abc12345"
        )
        service.reply()

        # non-listing events GET → forwarded as-is, no delegation to the view
        mock_view.assert_not_called()
        args, kwargs = mock_request.call_args
        self.assertTrue(
            args[1].endswith("/belleville/abc123def456abc123def456abc12345")
        )

    @patch("imio.smartweb.core.rest.authentic_sources.get_json")
    @patch("imio.smartweb.core.rest.authentic_sources.EventsEndpoint")
    @patch("imio.smartweb.core.rest.authentic_sources.get_default_events_view")
    def test_events_forwarder_date_range(self, mock_view, mock_endpoint, mock_get_json):
        mock_endpoint.return_value.query_url = "http://remote/@events?scoped"
        mock_get_json.return_value = {"items": []}
        view = MagicMock()
        mock_view.return_value = view

        # only_past_events → past range, paired with a pivot query date
        view.only_past_events = True
        service = self.traverse("/plone/@events_request_forwarder/@events")
        service.reply()
        self.assertEqual(self.request.form["event_dates.range"], "max")
        self.assertIn("event_dates.query", self.request.form)

        # a caller-provided range is respected
        service = self.traverse("/plone/@events_request_forwarder/@events")
        self.request.form["event_dates.range"] = "min"
        service.reply()
        self.assertEqual(self.request.form["event_dates.range"], "min")

    def test_request_forwarder_vocabularies_scoped_to_entity(self):
        forwarders = [
            ("@directory_request_forwarder", "directory", config.DIRECTORY_URL),
            ("@events_request_forwarder", "events", config.EVENTS_URL),
            ("@news_request_forwarder", "news", config.NEWS_URL),
        ]
        for service_name, request_type, base_url in forwarders:
            with self.subTest(request_type), requests_mock.Mocker() as m:
                entity_uid = api.portal.get_registry_record(
                    f"smartweb.{request_type}_entity_uid"
                )
                m.get(
                    f"{base_url}/@search?UID={entity_uid}",
                    json={"items": [{"@id": f"{base_url}/belleville"}]},
                )
                vocabulary_url = f"{base_url}/belleville/@vocabularies/my.vocabulary"
                items = [{"title": "Sport", "token": "Sport"}]
                m.get(vocabulary_url, json={"items": items, "items_total": 1})

                service = self.traverse(
                    f"/plone/{service_name}/@vocabularies/my.vocabulary"
                )
                response = service.reply()

                # local categories only exist on an entity: the forwarder
                # targets the site's entity instead of the authentic source root
                self.assertTrue(m.last_request.url.startswith(vocabulary_url))
                self.assertEqual(response["items"], items)

    def test_request_forwarder_vocabularies_entity_not_found(self):
        forwarders = [
            ("@directory_request_forwarder", "directory", config.DIRECTORY_URL),
            ("@events_request_forwarder", "events", config.EVENTS_URL),
            ("@news_request_forwarder", "news", config.NEWS_URL),
        ]
        for service_name, request_type, base_url in forwarders:
            with self.subTest(request_type), requests_mock.Mocker() as m:
                entity_uid = api.portal.get_registry_record(
                    f"smartweb.{request_type}_entity_uid"
                )
                m.get(f"{base_url}/@search?UID={entity_uid}", json={"items": []})
                vocabulary_url = f"{base_url}/@vocabularies/my.vocabulary"
                m.get(vocabulary_url, json={"items": [], "items_total": 0})

                service = self.traverse(
                    f"/plone/{service_name}/@vocabularies/my.vocabulary"
                )
                service.reply()

                # entity unknown to the authentic source → forwarded as-is to
                # its root
                self.assertTrue(m.last_request.url.startswith(vocabulary_url))
