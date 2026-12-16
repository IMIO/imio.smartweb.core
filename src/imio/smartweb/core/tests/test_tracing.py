# -*- coding: utf-8 -*-

from imio.smartweb.core.contents.rest.search.endpoint import ExtendedSearchHandler
from imio.smartweb.core.contents.rest.search.endpoint import searched_core
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import span_exporter
from imio.smartweb.core.utils import get_json
from opentelemetry.trace import StatusCode
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.memoize.ram import choose_cache
from z3c.caching.interfaces import ILastModified
from zope.component import queryMultiAdapter

import requests
import requests_mock


def spans_named(exporter, name):
    return [span for span in exporter.get_finished_spans() if span.name == name]


class TestSectionSpan(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.page = api.content.create(
            container=self.portal, type="imio.smartweb.Page", id="page"
        )
        self.section = api.content.create(
            container=self.page, type="imio.smartweb.SectionText", title="Text"
        )
        self.exporter = span_exporter()

    def test_section_rendering_is_a_span(self):
        for view_name in ("full_view_item", "full_view_item_without_edit"):
            self.exporter.clear()
            view = queryMultiAdapter((self.section, self.request), name=view_name)
            view()
            spans = spans_named(self.exporter, "smartweb.section")
            self.assertEqual(len(spans), 1, view_name)
            self.assertEqual(
                spans[0].attributes["smartweb.section.type"], "SectionText"
            )

    def test_page_view_has_one_span_per_section(self):
        api.content.create(
            container=self.page, type="imio.smartweb.SectionHTML", title="HTML"
        )
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        view()
        types = sorted(
            span.attributes["smartweb.section.type"]
            for span in spans_named(self.exporter, "smartweb.section")
        )
        self.assertEqual(types, ["SectionHTML", "SectionText"])


class TestRemoteSpan(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    url = "http://localhost:8080/Plone/@search"

    def setUp(self):
        self.exporter = span_exporter()

    def remote_span(self):
        spans = spans_named(self.exporter, "smartweb.remote")
        self.assertEqual(len(spans), 1)
        return spans[0]

    @requests_mock.Mocker()
    def test_ok(self, m):
        m.get(self.url, json={"items": [{}, {}]})
        self.assertEqual(get_json(self.url), {"items": [{}, {}]})
        span = self.remote_span()
        self.assertEqual(span.attributes["smartweb.remote.source"], "news")
        self.assertEqual(span.attributes["smartweb.remote.outcome"], "ok")
        self.assertEqual(span.attributes["smartweb.remote.items"], 2)
        self.assertEqual(span.status.status_code, StatusCode.UNSET)

    @requests_mock.Mocker()
    def test_other_source(self, m):
        url = "https://www.odwb.be/api"
        m.get(url, json={})
        get_json(url)
        span = self.remote_span()
        self.assertEqual(span.attributes["smartweb.remote.source"], "other")
        self.assertNotIn("smartweb.remote.items", span.attributes)

    @requests_mock.Mocker()
    def test_empty(self, m):
        m.get(self.url, text="")
        self.assertIsNone(get_json(self.url))
        span = self.remote_span()
        self.assertEqual(span.attributes["smartweb.remote.outcome"], "empty")
        self.assertEqual(span.status.status_code, StatusCode.UNSET)

    @requests_mock.Mocker()
    def test_failures_are_errors(self, m):
        cases = (
            ({"exc": requests.exceptions.ConnectTimeout}, "timeout"),
            ({"exc": requests.exceptions.ConnectionError}, "error"),
            ({"status_code": 503}, "http_503"),
        )
        for response, outcome in cases:
            self.exporter.clear()
            m.get(self.url, **response)
            self.assertIsNone(get_json(self.url))
            span = self.remote_span()
            self.assertEqual(span.attributes["smartweb.remote.outcome"], outcome)
            self.assertEqual(span.status.status_code, StatusCode.ERROR)
            self.assertEqual(span.status.description, outcome)


class TestLastModifiedSpan(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.page = api.content.create(
            container=self.portal, type="imio.smartweb.PortalPage", id="portalpage"
        )
        news = api.content.create(
            container=self.page, type="imio.smartweb.SectionNews", title="News"
        )
        news.related_news = "64f4cbee9a394a018a951f6d94452914"
        choose_cache(
            "imio.smartweb.core.contents.pages.caching._latest_news_modification"
        ).ramcache.invalidateAll()
        self.exporter = span_exporter()

    @requests_mock.Mocker()
    def test_news_call_nests_under_last_modified(self, m):
        m.get("http://localhost:8080/Plone/@search_newsitems", json={"items": []})
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        ILastModified(view)()
        (last_modified,) = spans_named(self.exporter, "smartweb.caching.last_modified")
        (remote,) = spans_named(self.exporter, "smartweb.remote")
        self.assertEqual(remote.parent.span_id, last_modified.context.span_id)


class TestSearchSpan(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def test_searched_core(self):
        self.assertEqual(searched_core({}), "site")
        for core in ("directory", "events", "news"):
            self.assertEqual(searched_core({"_core": core}), core)
        self.assertEqual(searched_core({"_core": "<script>"}), "other")

    def test_search_is_a_span(self):
        exporter = span_exporter()
        request = self.layer["request"]
        handler = ExtendedSearchHandler(self.layer["portal"], request)
        handler.search({"use_solr": False, "portal_type": "Document"})
        (span,) = spans_named(exporter, "smartweb.search")
        self.assertEqual(span.attributes["smartweb.search.core"], "site")
