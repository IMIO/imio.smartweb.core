# -*- coding: utf-8 -*-

from AccessControl.unauthorized import Unauthorized
from Acquisition import aq_base
from bs4 import BeautifulSoup
from DateTime import DateTime
from collective.geolocationbehavior.geolocation import IGeolocatable
from functools import reduce
from imio.smartweb.core.behaviors.new_tab import INewTab
from imio.smartweb.core.interfaces import IImioSmartwebCoreLayer
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import clear_cache
from imio.smartweb.core.tests.utils import get_json
from imio.smartweb.core.tests.utils import make_named_image
from imio.smartweb.core.tests.utils import get_sections_types
from plone import api
from plone.app.testing import login
from plone.app.testing import logout
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.formwidget.geolocation.geolocation import Geolocation
from plone.namedfile.file import NamedBlobFile
from plone.namedfile.file import NamedBlobImage
from plone.protect.authenticator import createToken
from time import sleep
from unittest import mock
from z3c.relationfield import RelationValue
from zope.component import getMultiAdapter
from zope.component import getUtility
from zope.component import queryMultiAdapter
from zope.interface import alsoProvides
from zope.intid.interfaces import IIntIds
from zope.lifecycleevent import modified

import json
import requests_mock


class TestSections(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def _changeUser(self, loginName):
        logout()
        login(self.portal, loginName)
        self.member = api.user.get_current()
        self.request["AUTHENTICATED_USER"] = self.member

    def setUp(self):
        # Number of sections where there is a title if section is empty.
        # sectionHTML,...
        self.NUMBER_OF_EMPTY_SECTIONS = len(get_sections_types("empty_section"))

        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            id="page",
        )

    def test_redirection(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
            id="text",
        )
        getMultiAdapter((section, self.request), name="view")()
        self.assertEqual(
            self.request.response.headers["location"],
            "http://nohost/plone/page#section-text",
        )

    def test_modification_date(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionGallery",
            title="Section Gallery",
        )
        first_modification = section.ModificationDate()
        sleep(1)
        # adding an image to a section causes a reindex of the section, thus
        # changes its last modification date
        api.content.create(
            container=section,
            type="Image",
            title="Image",
        )
        next_modification = section.ModificationDate()
        self.assertNotEqual(first_modification, next_modification)

    def test_files_informations(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionFiles",
            title="Section files",
        )
        file_obj = api.content.create(
            container=section,
            type="File",
            title="My file",
        )
        file_obj.file = NamedBlobFile(data="file data", filename="file.txt")
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn("1 KB", view())

    @requests_mock.Mocker()
    def test_video_section(self, m):
        youtube_oembed = get_json("resources/json_video_youtube_oembed_mock.json")
        vimeo_oembed = get_json("resources/json_video_vimeo_oembed_mock.json")
        m.get("https://www.youtube.com/oembed", text=json.dumps(youtube_oembed))
        m.get("https://vimeo.com/api/oembed.json", text=json.dumps(vimeo_oembed))

        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionVideo",
            title="Section video",
        )
        section.video_url = "https://www.youtube.com/watch?v=_dOAthafoGQ"
        view = queryMultiAdapter((section, self.request), name="view")
        embedded_video = view.get_embed_video()
        self.assertIn("iframe", embedded_video)
        self.assertIn(
            "https://www.youtube.com/embed/_dOAthafoGQ?feature=oembed", embedded_video
        )
        self.assertIn("(Youtube video)", embedded_video)

        section.video_url = "https://vimeo.com/110990510"
        view = queryMultiAdapter((section, self.request), name="view")
        embedded_video = view.get_embed_video()
        self.assertIn("iframe", embedded_video)
        self.assertIn("https://player.vimeo.com/video/110990510", embedded_video)
        self.assertIn("(Vimeo video)", embedded_video)

        # A removed / unavailable video (non-200 oembed) must degrade gracefully
        # instead of raising (regression: WEB-3538 accessibility override).
        # embeddify falls back to returning the plain url when no embed is built.
        m.get("https://vimeo.com/api/oembed.json", status_code=404)
        section.video_url = "https://vimeo.com/000000000"
        view = queryMultiAdapter((section, self.request), name="view")
        self.assertEqual(view.get_embed_video(), "https://vimeo.com/000000000")

    def test_external_content_section(self):
        setRoles(self.portal, TEST_USER_ID, ["Contributor"])
        with self.assertRaises(Unauthorized):
            api.content.create(
                container=self.page,
                type="imio.smartweb.SectionExternalContent",
                title="Section External Content",
            )
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionExternalContent",
            title="Section External Content",
        )

        section.external_content_url = "http://www.perdu.com"
        view = queryMultiAdapter((section, self.request), name="view")
        self.assertNotIn("iframe", view.contents)
        self.assertNotIn("class='eaglebe'", view.contents)
        self.assertIn('<p class="unknow_service">Unknow service</p>', view.contents)

    def test_map_section(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionMap",
            title="Section map",
        )
        IGeolocatable(section).geolocation = Geolocation(latitude="4.5", longitude="45")
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn("Section map", view())
        self.assertIn('class="pat-leaflet map"', view())

    def test_selections_section(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionSelections",
            title="Section selections",
        )
        page2 = api.content.create(
            container=self.portal, type="imio.smartweb.Page", title="Page 2"
        )
        intids = getUtility(IIntIds)
        section.selected_items = [
            RelationValue(intids.getId(page2)),
        ]
        view = queryMultiAdapter((section, self.request), name="table_view")
        self.assertIn("Page 2", [item[0]["title"] for item in view.items()])
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn("Page 2", view())

    def test_collection_section(self):
        portal_page = api.content.create(
            container=self.portal,
            type="imio.smartweb.PortalPage",
            title="Portal page",
        )
        section_gallery = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionGallery",
            title="Section gallery",
        )
        for i in range(0, 10):
            api.content.create(
                container=section_gallery,
                type="Image",
                title=f"Image{i}",
            )
        query = [
            {
                "i": "portal_type",
                "o": "plone.app.querystring.operation.selection.any",
                "v": ["Image"],
            }
        ]
        collection = api.content.create(
            container=self.portal,
            type="Collection",
            title="My collection",
        )
        collection.setQuery(query)
        self.assertEqual(len(collection.results()), 10)
        section_collection = api.content.create(
            container=portal_page,
            type="imio.smartweb.SectionCollection",
            title="Section collection",
        )
        intids = getUtility(IIntIds)
        section_collection.collection = RelationValue(intids.getId(collection))
        section_collection.max_nb_batches = 2
        section_collection.nb_results_by_batch = 3
        view = queryMultiAdapter((section_collection, self.request), name="table_view")
        items = view.items()
        self.assertEqual(len(items), 2)
        self.assertEqual(len(items[0]), 3)
        self.assertEqual(reduce(lambda count, r: count + len(r), items, 0), 6)
        section_collection.nb_results_by_batch = 1
        section_collection.max_nb_batches = 4
        view = queryMultiAdapter((section_collection, self.request), name="table_view")
        self.assertEqual(len(view.items()), 4)

    def test_sections_drag_and_drop_not_on_portal_pages(self):
        alsoProvides(self.request, IImioSmartwebCoreLayer)
        portal_page = api.content.create(
            container=self.portal,
            type="imio.smartweb.PortalPage",
            title="Portal page",
        )
        for page in [self.page, portal_page]:
            api.content.create(
                container=page,
                type="imio.smartweb.SectionText",
                title="Section",
            )
        html = getMultiAdapter((self.page, self.request), name="full_view")()
        self.assertIn("sortable-sections", html)
        self.assertIn("edit-section-move", html)
        html = getMultiAdapter((portal_page, self.request), name="full_view")()
        self.assertNotIn("sortable-sections", html)
        self.assertNotIn("edit-section-move", html)
        # nor for visitors
        api.content.transition(self.page, "publish")
        logout()
        html = getMultiAdapter((self.page, self.request), name="full_view")()
        self.assertNotIn("sortable-sections", html)
        self.assertNotIn("edit-section-move", html)

    def test_sections_ordering(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        alsoProvides(self.request, IImioSmartwebCoreLayer)
        api.content.create(
            container=page,
            type="imio.smartweb.SectionGallery",
            title="Section 1",
            id="section1",
        )
        api.content.create(
            container=page,
            type="imio.smartweb.SectionText",
            title="Section 2",
            id="section2",
        )
        self.assertListEqual(page.objectIds(), ["section1", "section2"])
        self.request.form["_authenticator"] = createToken()
        self.request.form["id"] = "section2"
        self.request.form["delta"] = "-1"
        self.request.form["orderedSectionsIds"] = '["section1", "section2"]'
        self.request.environ["REQUEST_METHOD"] = "POST"
        getMultiAdapter((page, self.request), name="reorder-section")()
        self.assertListEqual(page.objectIds(), ["section2", "section1"])

        self.request.form["id"] = "section1"
        self.request.form["delta"] = "-1"
        # wrong ordered sections ids
        self.request.form["orderedSectionsIds"] = '["section1", "section2"]'
        getMultiAdapter((page, self.request), name="reorder-section")()
        # nothing changes, and the outdated page is told so
        self.assertListEqual(page.objectIds(), ["section2", "section1"])
        self.assertEqual(self.request.response.getStatus(), 409)

    def test_empty_sections(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        api.content.transition(page, "publish")
        section_types = get_sections_types()
        for section_type in section_types:
            api.content.create(
                container=page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
        video_section = getattr(page, "title-of-my-imio-smartweb-sectionvideo")
        video_section.video_url = "https://www.youtube.com/watch?v=_dOAthafoGQ"
        selections_section = getattr(
            page, "title-of-my-imio-smartweb-sectionselections"
        )
        intids = getUtility(IIntIds)
        selections_section.selected_items = [
            RelationValue(intids.getId(self.page)),
        ]
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(
            # inline edition is disabled for now (can_edit_content() in
            # utils.py), so an editor sees the same plain-text title as an
            # anonymous visitor - no <span class="inline-title"> wrapper.
            view.count('<h2 class="section-title">Title of my '),
            len(section_types),
        )
        logout()
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(view.count('<h2 class="section-title">Title of my '), 5)

        login(self.portal, "test")
        gallery_section = getattr(page, "title-of-my-imio-smartweb-sectiongallery")
        api.content.create(
            container=gallery_section,
            type="Image",
            title="Image",
        )

        files_section = getattr(page, "title-of-my-imio-smartweb-sectionfiles")
        file_obj = api.content.create(
            container=files_section,
            type="File",
            title="My file",
        )
        file_obj.file = NamedBlobFile(data="file data", filename="file.txt")

        links_section = getattr(page, "title-of-my-imio-smartweb-sectionlinks")
        api.content.create(
            container=links_section,
            type="imio.smartweb.BlockLink",
            title="My link",
        )

        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(
            # inline edition is disabled for now (can_edit_content() in
            # utils.py), so an editor sees the same plain-text title as an
            # anonymous visitor - no <span class="inline-title"> wrapper.
            view.count('<h2 class="section-title">Title of my '),
            len(section_types),
        )

    def test_sections_titles(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        api.content.transition(page, "publish")
        section_types = get_sections_types()
        for section_type in section_types:
            api.content.create(
                container=page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
        video_section = getattr(page, "title-of-my-imio-smartweb-sectionvideo")
        video_section.video_url = "https://www.youtube.com/watch?v=_dOAthafoGQ"
        gallery_section = getattr(page, "title-of-my-imio-smartweb-sectiongallery")
        api.content.create(
            container=gallery_section,
            type="Image",
            title="Image",
        )
        files_section = getattr(page, "title-of-my-imio-smartweb-sectionfiles")
        file_obj = api.content.create(
            container=files_section,
            type="File",
            title="My file",
        )
        file_obj.file = NamedBlobFile(data="file data", filename="file.txt")
        links_section = getattr(page, "title-of-my-imio-smartweb-sectionlinks")
        api.content.create(
            container=links_section,
            type="imio.smartweb.BlockLink",
            title="My link",
        )
        selections_section = getattr(
            page, "title-of-my-imio-smartweb-sectionselections"
        )
        intids = getUtility(IIntIds)
        selections_section.selected_items = [
            RelationValue(intids.getId(self.page)),
        ]

        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(
            # inline edition is disabled for now (can_edit_content() in
            # utils.py), so an editor sees the same plain-text title as an
            # anonymous visitor - no <span class="inline-title"> wrapper.
            view.count('<h2 class="section-title">Title of my '),
            len(section_types),
        )
        # test hide_title
        for section_id in page.objectIds():
            section = getattr(page, section_id)
            section.hide_title = True
        # hide_title in login mode (add some specific css class)
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(
            # inline edition disabled for now, see comment above
            view.count('<h2 class="hidden-section-title hide-in-preview">Title of my '),
            self.NUMBER_OF_EMPTY_SECTIONS,
        )
        # hide_title in logout mode (no more <h2> / title)
        logout()
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertEqual(view.count("</h2>"), 0)

    def test_sections_titles_display_switch(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        api.content.transition(page, "publish")
        # We can't edit title visibility of Contact & Text sections.
        # And visibility of these sections titles is False.
        for section_type in [
            "imio.smartweb.SectionContact",
            "imio.smartweb.SectionText",
        ]:
            section = api.content.create(
                container=page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
            section.hide_title = True
            view = queryMultiAdapter((section, self.request), name="hide_section_title")
            view.hide_section_title()
            self.assertTrue(section.hide_title)
            view = queryMultiAdapter((section, self.request), name="show_section_title")
            view.show_section_title()
            self.assertTrue(section.hide_title)
            view = queryMultiAdapter((page, self.request), name="full_view")
            self.assertNotIn("Show title", view())

        section = api.content.create(
            container=page,
            type="imio.smartweb.SectionGallery",
            title="Title of my galery",
        )
        view = queryMultiAdapter((section, self.request), name="hide_section_title")
        view.hide_section_title()
        self.assertTrue(section.hide_title)
        view = queryMultiAdapter((section, self.request), name="show_section_title")
        view.show_section_title()
        self.assertFalse(section.hide_title)

    def test_sections_collapsible(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        api.content.transition(page, "publish")
        section_types = get_sections_types()
        for section_type in section_types:
            api.content.create(
                container=page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
        video_section = getattr(page, "title-of-my-imio-smartweb-sectionvideo")
        video_section.video_url = "https://www.youtube.com/watch?v=_dOAthafoGQ"
        gallery_section = getattr(page, "title-of-my-imio-smartweb-sectiongallery")
        api.content.create(
            container=gallery_section,
            type="Image",
            title="Image",
        )
        files_section = getattr(page, "title-of-my-imio-smartweb-sectionfiles")
        file_obj = api.content.create(
            container=files_section,
            type="File",
            title="My file",
        )
        file_obj.file = NamedBlobFile(data="file data", filename="file.txt")
        links_section = getattr(page, "title-of-my-imio-smartweb-sectionlinks")
        api.content.create(
            container=links_section,
            type="imio.smartweb.BlockLink",
            title="My link",
        )
        postit_section = getattr(page, "title-of-my-imio-smartweb-sectionpostit")
        postits = [{"title": "postit1", "subtitle": "", "description": ""}]
        postit_section.postits = postits

        selections_section = getattr(
            page, "title-of-my-imio-smartweb-sectionselections"
        )
        intids = getUtility(IIntIds)
        selections_section.selected_items = [
            RelationValue(intids.getId(self.page)),
        ]

        for section_id in page.objectIds():
            section = getattr(page, section_id)
            section.collapsible_section = True
            modified(section)
            self.assertFalse(section.hide_title)
        view = queryMultiAdapter((page, self.request), name="full_view")()
        soup = BeautifulSoup(view)
        collapsables = soup.select("div.body-section.collapse")
        self.assertEqual(len(collapsables), len(section_types))

    def test_sections_collapsible_hide_title(self):
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Page",
        )
        section = api.content.create(
            container=page,
            type="imio.smartweb.SectionHTML",
            title="Section HTML",
        )
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertIn("Hide title", view)
        section.collapsible_section = True
        modified(section)
        view = queryMultiAdapter((page, self.request), name="full_view")()
        self.assertNotIn("Hide title", view)
        self.assertFalse(section.hide_title)
        view = queryMultiAdapter((section, self.request), name="hide_section_title")
        view.hide_section_title()
        self.assertFalse(section.hide_title)

    def test_sections_worflows(self):
        wf_tool = api.portal.get_tool("portal_workflow")
        section_types = get_sections_types()
        for section_type in section_types:
            obj = api.content.create(
                container=self.page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
            chain = wf_tool.getChainFor(obj)
            self.assertEqual(chain, ())

    def test_section_html(self):
        section_html = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionHTML",
            title="Section html",
            id="section-html",
            html="",
        )
        section_html.html = (
            '<div><h1>Perdu.com</h1><embed src="http://www.perdu.com"></embed></div>'
        )
        modified(section_html)
        page_html = getMultiAdapter((self.page, self.request), name="full_view")()
        self.assertIn("Perdu.com", page_html)
        self.assertNotIn("iframe", page_html)

    def test_link_section(self):
        links_section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionLinks",
            title="Section links",
        )
        api.content.transition(self.page, "publish")
        link = api.content.create(
            container=links_section,
            type="imio.smartweb.BlockLink",
            title="My link",
        )
        view = getMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn(
            '<a class="table_image no-image" title="My link" href="http://nohost/plone/page/section-links/my-link" target="" rel="">',
            view(),
        )
        link.image = NamedBlobImage(**make_named_image())
        self.assertIn(
            '<a class="table_image" title="My link" href="http://nohost/plone/page/section-links/my-link" target="" rel="">',
            view(),
        )
        INewTab(link).open_in_new_tab = True
        self.assertNotIn(
            '<a class="table_image" href="http://nohost/plone/page/section-links/my-link" target="_blank">',
            view(),
        )
        logout()
        clear_cache(self.request)
        view = getMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn(
            '<a class="table_image" title="My link (New tab)" href="http://nohost/plone/page/section-links/my-link" target="_blank" rel="noopener">',
            view(),
        )
        link.remoteUrl = "http://www.perdu.com"
        view = getMultiAdapter((self.page, self.request), name="full_view")
        self.assertIn("www.perdu.com", view())
        self.assertNotIn(
            'href="http://nohost/plone/page/section-links/my-link"', view()
        )
        clear_cache(self.request)
        self._changeUser("test")
        view = getMultiAdapter((self.page, self.request), name="full_view")
        self.assertNotIn("www.perdu.com", view())
        self.assertIn('href="http://nohost/plone/page/section-links/my-link"', view())

    def test_link_section_items_description(self):
        links_section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionLinks",
            title="Section links",
        )
        link = api.content.create(
            container=links_section,
            type="imio.smartweb.BlockLink",
            title="My link",
            description="My link description",
        )
        self.assertFalse(link.show_description)
        for view_name in ("table_view", "carousel_view"):
            links_section.setLayout(view_name)
            view = getMultiAdapter((self.page, self.request), name="full_view")
            self.assertNotIn("My link description", view())
        link.show_description = True
        for view_name in ("table_view", "carousel_view"):
            links_section.setLayout(view_name)
            view = getMultiAdapter((self.page, self.request), name="full_view")
            self.assertIn("My link description", view())

    def test_background_style(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        self.assertEqual(view.background_style(section), "")
        section.background_image = NamedBlobImage(**make_named_image())
        self.assertIn(
            "background-image:url(http://nohost/plone/page/section-text/@@images/background_image-750",
            view.background_style(section),
        )

    def test_get_class(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        view = queryMultiAdapter((self.page, self.request), name="full_view")
        # bootstrap_css_class defaults to "col-sm-12" (full width)
        self.assertEqual(view.get_class(section), "sectiontext col-sm-12")
        section.css_class = "my-css"
        self.assertEqual(view.get_class(section), "sectiontext my-css col-sm-12")
        section.bootstrap_css_class = "col-sm-3"
        self.assertEqual(view.get_class(section), "sectiontext my-css col-sm-3")
        section.section_alignment = "text"
        self.assertEqual(
            view.get_class(section), "sectiontext my-css col-sm-3 container-se-text"
        )
        section.background_image = NamedBlobImage(**make_named_image())
        self.assertEqual(
            view.get_class(section),
            "sectiontext my-css col-sm-3 container-se-text with-background",
        )

    def test_section_alignment_field(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        self.assertEqual(section.section_alignment, "main")
        section.section_alignment = "text"
        self.assertEqual(section.section_alignment, "text")

    def test_section_alignment_restricts_width_on_modify(self):
        # Standard edit form path: bypasses save_size/save_alignment entirely,
        # so the invariant is enforced by the modified_section subscriber.
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        section.section_alignment = "text"
        section.bootstrap_css_class = "col-sm-4"
        modified(section)
        self.assertEqual(section.bootstrap_css_class, "col-sm-12")

        # Full/half width remain untouched.
        section.bootstrap_css_class = "col-sm-6"
        modified(section)
        self.assertEqual(section.bootstrap_css_class, "col-sm-6")

    def test_sections_history(self):
        api.content.transition(self.page, "publish")
        section_types = get_sections_types()
        page_view = queryMultiAdapter((self.page, self.request), name="full_view")()
        count_historyview_link = page_view.count("@@historyview")
        self.assertEqual(count_historyview_link, 1)
        for section_type in section_types:
            api.content.create(
                container=self.page,
                type=section_type,
                title="Title of my {}".format(section_type),
            )
        page_view = queryMultiAdapter((self.page, self.request), name="full_view")()
        section_text = api.content.find(portal_type="imio.smartweb.SectionText")[0]
        self.assertIn(f"{section_text.getURL()}/@@historyview", page_view)
        # One more history view link on SectionText
        self.assertEqual(page_view.count("@@historyview"), count_historyview_link + 1)

    def _move_page_modified_to_the_past(self):
        past = DateTime() - 1
        self.page.setModificationDate(past)
        self.page.reindexObject(idxs=["modified"])
        return past

    def assertPageModifiedSince(self, past):
        """The page has a new modification date, also known by the catalog"""
        self.assertGreater(self.page.modified(), past)
        brain = api.content.find(UID=self.page.UID())[0]
        self.assertEqual(brain.modified, self.page.modified())

    def _reorder_section(self, section_id, ordered_ids):
        alsoProvides(self.request, IImioSmartwebCoreLayer)
        self.request.form["_authenticator"] = createToken()
        self.request.form["id"] = section_id
        self.request.form["delta"] = "-1"
        self.request.form["orderedSectionsIds"] = json.dumps(ordered_ids)
        self.request.environ["REQUEST_METHOD"] = "POST"
        getMultiAdapter((self.page, self.request), name="reorder-section")()

    def test_delete_section_updates_page(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionText",
            title="Section text",
        )
        past = self._move_page_modified_to_the_past()
        api.content.delete(section)
        self.assertPageModifiedSince(past)

    def test_delete_section_updates_page_searchable_text(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionGallery",
            title="Ornithorynque",
        )
        query = {"SearchableText": "Ornithorynque", "portal_type": "imio.smartweb.Page"}
        self.assertEqual(len(api.content.find(**query)), 1)
        api.content.delete(section)
        self.assertEqual(len(api.content.find(**query)), 0)

    def test_reorder_sections_updates_page(self):
        for section_id in ["section1", "section2"]:
            api.content.create(
                container=self.page,
                type="imio.smartweb.SectionText",
                title=section_id,
                id=section_id,
            )
        past = self._move_page_modified_to_the_past()
        self._reorder_section("section2", ["section1", "section2"])
        self.assertListEqual(self.page.objectIds(), ["section2", "section1"])
        self.assertPageModifiedSince(past)

    def test_hide_and_show_section_title_update_page(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionGallery",
            title="Section gallery",
        )
        past = self._move_page_modified_to_the_past()
        view = queryMultiAdapter((section, self.request), name="hide_section_title")
        view.hide_section_title()
        self.assertTrue(section.hide_title)
        self.assertPageModifiedSince(past)
        past = self._move_page_modified_to_the_past()
        view = queryMultiAdapter((section, self.request), name="show_section_title")
        view.show_section_title()
        self.assertFalse(section.hide_title)
        self.assertPageModifiedSince(past)

    def test_section_children_update_page(self):
        section = api.content.create(
            container=self.page,
            type="imio.smartweb.SectionLinks",
            title="Section links",
        )
        past = self._move_page_modified_to_the_past()
        link = api.content.create(
            container=section,
            type="imio.smartweb.BlockLink",
            title="Recyparcs",
            remoteUrl="https://www.imio.be",
        )
        self.assertPageModifiedSince(past)
        past = self._move_page_modified_to_the_past()
        link.title = "Parcs à conteneurs"
        modified(link)
        self.assertPageModifiedSince(past)
        past = self._move_page_modified_to_the_past()
        api.content.delete(link)
        self.assertPageModifiedSince(past)

    def test_page_reindexed_once_per_section_change(self):
        # Exception to "do not mock Plone" (validated for this test only): a spy
        # (wraps=) counts the calls to the real reindexObject, which still runs.
        # Each change of the sections of a page must reindex the page once.
        page_class = type(aq_base(self.page))
        with mock.patch.object(
            page_class, "reindexObject", autospec=True, wraps=page_class.reindexObject
        ) as spy:
            section = api.content.create(
                container=self.page,
                type="imio.smartweb.SectionText",
                title="section1",
                id="section1",
            )
            api.content.create(
                container=self.page,
                type="imio.smartweb.SectionText",
                title="section2",
                id="section2",
            )
            self.assertEqual(self._page_reindex_count(spy), 2)
            spy.reset_mock()
            self._reorder_section("section2", ["section1", "section2"])
            self.assertEqual(self._page_reindex_count(spy), 1)
            spy.reset_mock()
            api.content.delete(section)
            self.assertEqual(self._page_reindex_count(spy), 1)

    def _page_reindex_count(self, spy):
        """Number of full reindexes of the page (partial ones, like the
        cmf_uid set by CMFEditions on the first versioned section, are not
        redundant work)"""
        page = aq_base(self.page)
        return len(
            [
                c
                for c in spy.call_args_list
                if aq_base(c.args[0]) is page and not c.kwargs.get("idxs")
            ]
        )
