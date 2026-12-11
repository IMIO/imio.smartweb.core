# -*- coding: utf-8 -*-

from bs4 import BeautifulSoup
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_FUNCTIONAL_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import get_json
from imio.smartweb.core.viewlets.navigation import ImprovedGlobalSectionsViewlet
from plone import api
from plone.app.layout.viewlets.common import GlobalSectionsViewlet
from plone.app.testing import setRoles
from plone.app.testing import TEST_USER_ID
from plone.dexterity.content import ASSIGNABLE_CACHE_KEY
from Products.Five.browser.pagetemplatefile import ViewPageTemplateFile
from unittest.mock import patch
from z3c.relationfield import RelationValue
from zope.component import getMultiAdapter
from zope.component import getUtility
from zope.intid.interfaces import IIntIds

# The menu template is a z3c.jbot override, which the test setup does not
# apply: render it directly with the viewlet.
SECTIONS_TEMPLATE = ViewPageTemplateFile(
    "../browser/overrides/plone.app.layout.viewlets.sections.pt"
)


class TestNavigation(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_FUNCTIONAL_TESTING

    def setUp(self):
        """Custom shared utility setup for tests."""
        self.request = self.layer["request"]
        self.portal = self.layer["portal"]
        setRoles(self.portal, TEST_USER_ID, ["Manager"])
        self.folder = api.content.create(
            container=self.portal,
            type="imio.smartweb.Folder",
            title="Folder",
            id="folder",
        )
        # avoid cached empty value for instance behaviors
        delattr(self.request, ASSIGNABLE_CACHE_KEY)

    def test_remove_subsites_children(self):
        subfolder = api.content.create(
            container=self.folder,
            type="imio.smartweb.Folder",
            title="Subfolder",
            id="subfolder",
        )
        api.content.create(
            container=subfolder,
            type="imio.smartweb.Page",
            title="Subpage",
            id="subpage",
        )
        viewlet = ImprovedGlobalSectionsViewlet(self.portal, self.request, None, None)
        viewlet.update()
        self.assertEqual(len(viewlet.navtree), 3)
        self.assertEqual(len(viewlet.navtree["/plone/folder"]), 1)
        self.assertIn("subfolder", viewlet.render_globalnav())
        self.assertIn("subpage", viewlet.render_globalnav())
        view = getMultiAdapter((self.folder, self.request), name="subsite_settings")
        view.enable()
        viewlet.remove_subsites_children()
        self.assertEqual(len(viewlet.navtree), 1)
        self.assertEqual(len(viewlet.navtree["/plone/folder"]), 0)
        self.assertNotIn("subfolder", viewlet.render_globalnav())
        self.assertNotIn("subpage", viewlet.render_globalnav())

    def test_remove_minisite(self):
        subfolder = api.content.create(
            container=self.folder,
            type="imio.smartweb.Folder",
            title="Subfolder",
            id="subfolder",
        )
        api.content.create(
            container=subfolder,
            type="imio.smartweb.Page",
            title="Subpage",
            id="subpage",
        )
        viewlet = ImprovedGlobalSectionsViewlet(self.portal, self.request, None, None)
        viewlet.update()
        self.assertEqual(len(viewlet.navtree), 3)
        self.assertEqual(len(viewlet.navtree["/plone/folder"]), 1)
        self.assertIn("subfolder", viewlet.render_globalnav())
        self.assertIn("subpage", viewlet.render_globalnav())
        view = getMultiAdapter((self.folder, self.request), name="minisite_settings")
        view.enable()
        viewlet.remove_minisites()
        self.assertEqual(len(viewlet.navtree), 1)
        self.assertEqual(len(viewlet.navtree["/plone/folder"]), 0)
        self.assertNotIn("subfolder", viewlet.render_globalnav())
        self.assertNotIn("subpage", viewlet.render_globalnav())

    def test_portal_link_in_minisite_menu(self):
        other = api.content.create(
            container=self.portal,
            type="imio.smartweb.Folder",
            title="Other",
            id="other",
        )
        viewlet = ImprovedGlobalSectionsViewlet(other, self.request, None, None)
        viewlet.update()
        self.assertIsNone(viewlet.portal_link)
        self.assertNotIn("to-portal-menu", SECTIONS_TEMPLATE(viewlet))

        view = getMultiAdapter((self.folder, self.request), name="minisite_settings")
        view.enable()
        page = api.content.create(
            container=self.folder,
            type="imio.smartweb.Page",
            title="Page",
            id="page",
        )
        viewlet = ImprovedGlobalSectionsViewlet(page, self.request, None, None)
        viewlet.update()
        portal_url = self.portal.absolute_url()
        self.assertEqual(viewlet.portal_link, {"url": portal_url, "hostname": "nohost"})
        soup = BeautifulSoup(SECTIONS_TEMPLATE(viewlet), "html.parser")
        # in the menu panel, after the menu list: not a menu item
        link = soup.select_one("#portal-globalnav-collapse > a.to-portal-menu")
        self.assertEqual(link["href"], portal_url)
        self.assertIn("nohost", link.text)
        self.assertIsNone(soup.select_one("#portal-globalnav .to-portal-menu"))

        # the override also applies to Plone's viewlet, without portal_link
        viewlet = GlobalSectionsViewlet(page, self.request, None, None)
        viewlet.update()
        self.assertNotIn("to-portal-menu", SECTIONS_TEMPLATE(viewlet))

    @patch("imio.smartweb.core.subscribers.get_basic_auth_json")
    @patch("imio.smartweb.core.subscribers.get_value_from_registry")
    def test_campaignview_in_navigation(
        self, m_get_value_from_registry, m_get_basic_auth_json
    ):
        m_get_value_from_registry.return_value = (
            "https://staging3-formulaires.guichet-citoyen.be/api"
        )
        m_get_basic_auth_json.return_value = get_json(
            "resources/json_ideabox_campaign.json"
        )
        api.content.create(
            container=self.folder,
            type="imio.smartweb.CampaignView",
            id="campaign",
            linked_campaign="2",
        )
        viewlet = ImprovedGlobalSectionsViewlet(self.portal, self.request, None, None)
        viewlet.update()
        self.assertIn("Sprint iMio Fall 2024", viewlet.render_globalnav())

    def test_quick_accesses(self):
        api.portal.set_registry_record("plone.navigation_depth", 4)
        subfolder = api.content.create(
            container=self.folder,
            type="imio.smartweb.Folder",
            title="Subfolder level 2",
        )
        subsubfolder = api.content.create(
            container=subfolder,
            type="imio.smartweb.Folder",
            title="Subfolder level 3",
        )
        api.content.create(
            container=subsubfolder,
            type="imio.smartweb.Folder",
            title="Subfolder level 4 (to display submenu)",
        )
        page = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Quick Page everywhere",
        )
        page_sub = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Quick Page Sub",
        )
        page_sub_sub = api.content.create(
            container=self.portal,
            type="imio.smartweb.Page",
            title="Quick Page Su-Sub",
        )
        viewlet = ImprovedGlobalSectionsViewlet(self.portal, self.request, None, None)
        viewlet.update()
        self.assertNotIn('<li class="quick-access">', viewlet.render_globalnav())

        # Quick access on first level folder
        intids = getUtility(IIntIds)
        self.folder.quick_access_items = [
            RelationValue(intids.getId(page)),
        ]
        self.folder.reindexObject()
        html = viewlet.render_globalnav()
        self.assertIn('<li class="quick-access">', html)
        self.assertEqual(html.count('<li class="quick-access">'), 1)

        soup = BeautifulSoup(html)
        qa = soup.find("li", {"class": "nav_folder"}).find(
            "li", {"class": "quick-access"}
        )

        self.assertEqual(len(qa.find_all("li")), 1)
        self.assertIsNotNone(qa.find("li", {"class": "nav_quick-page-everywhere"}))

        # Quick access on second level folder
        intids = getUtility(IIntIds)
        subfolder.quick_access_items = [
            RelationValue(intids.getId(page)),
            RelationValue(intids.getId(page_sub)),
        ]
        subfolder.reindexObject()
        html = viewlet.render_globalnav()
        self.assertEqual(html.count('<li class="quick-access">'), 2)

        soup = BeautifulSoup(html)
        qa = soup.find("li", {"class": "nav_subfolder-level-2"}).find(
            "li", {"class": "quick-access"}
        )

        self.assertEqual(len(qa.find_all("li")), 2)
        self.assertIsNotNone(qa.find("li", {"class": "nav_quick-page-sub"}))

        # Quick access on third level folder
        intids = getUtility(IIntIds)
        subsubfolder.quick_access_items = [
            RelationValue(intids.getId(page)),
            RelationValue(intids.getId(page_sub_sub)),
        ]
        subsubfolder.reindexObject()
        html = viewlet.render_globalnav()
        self.assertEqual(html.count('<li class="quick-access">'), 3)

        soup = BeautifulSoup(html)
        qa = soup.find("li", {"class": "nav_subfolder-level-3"}).find(
            "li", {"class": "quick-access"}
        )

        self.assertEqual(len(qa.find_all("li")), 2)
        self.assertIsNotNone(qa.find("li", {"class": "nav_quick-page-su-sub"}))
