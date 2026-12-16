# -*- coding: utf-8 -*-

from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import span_exporter
from plone import api
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from zope.component import queryMultiAdapter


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
