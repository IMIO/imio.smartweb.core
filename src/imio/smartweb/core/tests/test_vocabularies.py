# -*- coding: utf-8 -*-

from freezegun import freeze_time
from imio.smartweb.common.utils import get_vocabulary
from imio.smartweb.core import config
from imio.smartweb.core.testing import IMIO_SMARTWEB_CORE_INTEGRATION_TESTING
from imio.smartweb.core.testing import ImioSmartwebTestCase
from imio.smartweb.core.tests.utils import clear_procedures_cache
from imio.smartweb.core.tests.utils import get_json
from plone import api
from unittest.mock import patch
from zope.component import getUtility
from zope.schema.interfaces import IVocabularyFactory

import json
import re
import requests
import requests_mock

GUICHET_URL = "https://demo-formulaires.guichet-citoyen.be/api/formdefs/"


class TestVocabularies(ImioSmartwebTestCase):
    layer = IMIO_SMARTWEB_CORE_INTEGRATION_TESTING

    def setUp(self):
        self.portal = self.layer["portal"]
        self.json_procedures_raw_mock = get_json(
            "resources/json_procedures_raw_mock.json"
        )
        self.json_contacts_raw_mock = get_json("resources/json_contacts_raw_mock.json")
        self.json_empty_contacts_raw_mock = get_json(
            "resources/json_no_contact_raw_mock.json"
        )
        self.contact_search_url = "http://localhost:8080/Plone/@search?portal_type=imio.directory.Contact&selected_entities=396907b3b1b04a97896b12cc792c77f8&sort_on=breadcrumb&b_size=1000000&metadata_fields=UID&metadata_fields=breadcrumb"
        # imio.smartweb.common's RemoteDirectoryEntitiesVocabularyFactory caches
        # successful (non-empty) lookups for 300s in a `_cache` dict on the
        # singleton utility (not request-scoped, so `clear_cache()`/
        # `plone.memoize` invalidation doesn't touch it). Without resetting it
        # here, a non-empty result cached by an earlier test can leak into
        # whichever test runs next for the same (directory_url, language) key,
        # regardless of what this test mocks.
        getUtility(
            IVocabularyFactory, "imio.smartweb.vocabulary.RemoteDirectoryEntities"
        )._cache.clear()
        clear_procedures_cache()

    def test_icons(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.Icons", 64)
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.Icons")
        term = vocabulary.getTerm("action.email")
        self.assertEqual(term.title, "Action - Email")

    def test_control_panel_icons(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.ControlPanelIcons", 0)
        api.portal.set_registry_record(
            "smartweb.svg_icon_preview_rows",
            [
                {
                    "icon_name": "zebra",
                    "svg_file": "<svg xmlns='http://www.w3.org/2000/svg'></svg>",
                    "icon_preview": "",
                },
                {
                    "icon_name": "agenda",
                    "svg_file": "<svg xmlns='http://www.w3.org/2000/svg'></svg>",
                    "icon_preview": "",
                },
                {
                    "icon_name": "ignored.empty.file",
                    "svg_file": "",
                    "icon_preview": "",
                },
                {
                    "icon_name": "agenda",
                    "svg_file": "<svg xmlns='http://www.w3.org/2000/svg'></svg>",
                    "icon_preview": "",
                },
            ],
        )
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.ControlPanelIcons")
        self.assertEqual([term.value for term in vocabulary], ["agenda", "zebra"])
        self.assertEqual(vocabulary.getTerm("agenda").title, "agenda")

    @requests_mock.Mocker()
    def test_procedure_keys(self, m):
        GUICHET = re.compile(
            r"https://demo-formulaires\.guichet-citoyen\.be/api/formdefs/.*"
        )
        m.get(GUICHET, text=json.dumps(self.json_procedures_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 3)
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.PublikProcedures")
        self.assertEqual(
            vocabulary.getTerm(
                "https://demo-formulaires.guichet-citoyen.be/acte-de-deces/"
            ).title,
            "Acte de d\\u00e9c\\u00e8s",
        )
        self.assertEqual(
            vocabulary.getTerm(
                "https://demo-formulaires.guichet-citoyen.be/acte-de-divorce/"
            ).title,
            "Acte de divorce",
        )
        self.assertEqual(
            vocabulary.getTerm(
                "https://demo-formulaires.guichet-citoyen.be/acte-de-mariage/"
            ).title,
            "Acte de mariage",
        )
        m.get(
            GUICHET,
            text=json.dumps(self.json_procedures_raw_mock),
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 3)

    @requests_mock.Mocker()
    def test_procedure_search(self, m):
        procedures = [
            {
                "url": f"https://demo-formulaires.guichet-citoyen.be/procedure-{i}/",
                "title": f"Procedure {i}",
            }
            for i in range(1, 12)
        ] + [
            {
                "url": "https://demo-formulaires.guichet-citoyen.be/acte-de-deces/",
                "title": "Acte de décès",
            },
            {
                "url": "https://demo-formulaires.guichet-citoyen.be/acte-de-mariage/",
                "title": "Acte de mariage",
            },
        ]
        m.get(GUICHET_URL, json={"data": procedures})
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.PublikProcedures")
        all_titles = [procedure["title"] for procedure in procedures]
        self.assertEqual([t.title for t in vocabulary.search("")], all_titles)
        self.assertEqual([t.title for t in vocabulary.search("ac")], all_titles)
        self.assertEqual(
            [t.title for t in vocabulary.search("acte")],
            ["Acte de décès", "Acte de mariage"],
        )
        self.assertEqual(
            [t.title for t in vocabulary.search(" DECES ")], ["Acte de décès"]
        )

    @requests_mock.Mocker()
    def test_get_procedures(self, m):
        m.get(GUICHET_URL, status_code=404)
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 0)

        m.get(GUICHET_URL, text=json.dumps(self.json_procedures_raw_mock))
        with freeze_time("2026-12-04 10:00:00"):
            self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 3)
            self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 3)
        self.assertEqual(m.call_count, 2)

        with freeze_time("2026-12-04 10:05:00"):
            self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 3)
        self.assertEqual(m.call_count, 3)

    @requests_mock.Mocker()
    def test_procedure_error_values(self, m):
        m.get(GUICHET_URL, exc=requests.exceptions.ConnectTimeout)
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 0)

        m.get(GUICHET_URL, status_code=404)
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 0)

        api.portal.set_registry_record("smartweb.url_ts", "")
        m.get(GUICHET_URL, text=json.dumps(self.json_procedures_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.PublikProcedures", 0)

    def test_categories_display(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.CategoriesDisplay", 3)

    def test_bootstrap_css(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.BootstrapCSS", 6)
        # Always all 6 terms, regardless of context: the restriction to
        # full/half width when a section is aligned with the text sections
        # container is enforced in JS (both edit forms) and server-side
        # (SectionView.save_alignment / subscriber._enforce_text_alignment_width),
        # not by filtering the vocabulary itself (that would remove the other
        # options from the rendered markup, leaving nothing for JS to restore
        # when switching back to "main" alignment).
        factory = getUtility(
            IVocabularyFactory, "imio.smartweb.vocabulary.BootstrapCSS"
        )

        class FakeSection:
            section_alignment = "text"

        self.assertEqual(len(factory(FakeSection())), 6)

    def test_section_alignment(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.SectionAlignment", 2)

    def test_orientation(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.Orientation", 3)

    def test_subsite_display_mode(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.SubsiteDisplayMode", 3)

    def test_contact_blocks(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.ContactBlocks", 10)

    @requests_mock.Mocker()
    def test_empty_remote_directory_entities(self, m):
        m.get(
            self.contact_search_url, text=json.dumps(self.json_empty_contacts_raw_mock)
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteDirectoryEntities", 0)

    @requests_mock.Mocker()
    def test_remote_directory_entities(self, m):
        json_entities_raw_mock = get_json(
            "resources/json_directory_entities_raw_mock.json"
        )
        url = "{}/@search?portal_type=imio.directory.Entity&sort_on=sortable_title&b_size=3000&metadata_fields=UID".format(
            config.DIRECTORY_URL
        )
        m.get(url, text=json.dumps(json_entities_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteDirectoryEntities", 2)
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.RemoteDirectoryEntities")
        self.assertEqual(
            vocabulary.getTerm("7c69f9a738ec497c819725c55888ee3a").title,
            "Belleville",
        )

    @requests_mock.Mocker()
    def test_remote_agendas(self, m):
        json_entities_raw_mock = get_json(
            "resources/json_events_entities_raw_mock.json"
        )
        url = f"{config.EVENTS_URL}/@search?UID=7c69f9a738ec497c819725c55888ee31"
        m.get(url, text=json.dumps(json_entities_raw_mock))
        json_agendas_raw_mock = get_json("resources/json_events_agendas_raw_mock.json")
        url = f"{config.EVENTS_URL}/imio-events-entity/@search?portal_type=imio.events.Agenda&sort_on=sortable_title&b_size=1000000&metadata_fields=UID"
        m.get(url, text=json.dumps(json_agendas_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteAgendas", 2)
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.RemoteAgendas")
        self.assertEqual(
            vocabulary.getTerm("64f4cbee9a394a018a951f6d94452914").title,
            "Agenda administration de Belleville",
        )

    @requests_mock.Mocker()
    def test_remote_news_empty_entity(self, m):
        # mock "control panel" to set entity
        url = "http://localhost:8080/Plone/@search?metadata_fields=UID&portal_type=imio.news.Entity"
        json_entities_raw_mock = get_json("resources/json_news_entities_raw_mock.json")
        m.get(url, text=json.dumps(json_entities_raw_mock))
        api.portal.set_registry_record(
            "smartweb.news_entity_uid", "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"
        )

        # mock 2 : search one entity
        json_entity_raw_mock = get_json("resources/json_search_one_news_entity.json")
        url = f"{config.NEWS_URL}/@search?UID=zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"
        m.get(url, text=json.dumps(json_entity_raw_mock))

        # mock 3
        json_no_newsfolder_raw_mock = get_json(
            "resources/json_no_newsfolder_raw_mock.json"
        )
        url = "http://localhost:8080/Plone/imio-news-empty-entity/@search?portal_type=imio.news.NewsFolder&sort_on=sortable_title&b_size=1000000&metadata_fields=UID"
        m.get(url, text=json.dumps(json_no_newsfolder_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteNewsFolders", 0)

    @requests_mock.Mocker()
    def test_remote_newsfolder(self, m):
        json_entities_raw_mock = get_json("resources/json_news_entities_raw_mock.json")
        url = f"{config.NEWS_URL}/@search?UID=7c69f9a738ec497c819725c55888ee32"
        m.get(url, text=json.dumps(json_entities_raw_mock))
        json_newsfolder_raw_mock = get_json(
            "resources/json_news_newsfolder_raw_mock.json"
        )
        url = f"{config.NEWS_URL}/imio-news-entity/@search?portal_type=imio.news.NewsFolder&sort_on=sortable_title&b_size=1000000&metadata_fields=UID"
        m.get(url, text=json.dumps(json_newsfolder_raw_mock))
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteNewsFolders", 2)
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.RemoteNewsFolders")
        self.assertEqual(
            vocabulary.getTerm("64f4cbee9a394a018a951f6d94452914").title,
            "News folder : Administration de Belleville",
        )

    @requests_mock.Mocker()
    def test_remote_contacts_error_values(self, m):
        m.get(self.contact_search_url, exc=requests.exceptions.ConnectTimeout)
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 0)
        m.get(self.contact_search_url, status_code=404)
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 0)

    @requests_mock.Mocker()
    def test_remote_contacts_follow_the_directory_generation(self, m):
        # the directory gives a new generation when a contact changes:
        # the new contacts are in the vocabulary at once
        generation_url = f"{config.DIRECTORY_URL}/@search_generation?selected_entities=396907b3b1b04a97896b12cc792c77f8"
        m.get(generation_url, json={"generation": 1001})
        m.get(
            f"{self.contact_search_url}&cache_key=1001",
            json=self.json_empty_contacts_raw_mock,
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 0)

        # same generation: the contacts come from the cache
        m.get(
            f"{self.contact_search_url}&cache_key=1001",
            json=self.json_contacts_raw_mock,
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 0)

        # new contact in the directory
        m.get(generation_url, json={"generation": 1002})
        m.get(
            f"{self.contact_search_url}&cache_key=1002",
            json=self.json_contacts_raw_mock,
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 2)

    @requests_mock.Mocker()
    def test_empty_remote_contacts(self, m):
        m.get(
            self.contact_search_url, text=json.dumps(self.json_empty_contacts_raw_mock)
        )
        self.assertVocabularyLen("imio.smartweb.vocabulary.RemoteContacts", 0)

    def test_alignment(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.Alignment", 4)

    def test_image_size(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.ImageSize", 2)

    def test_concat_category_topics_vocabulary(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.CategoryAndTopics", 126)

    def test_gallery_mode(self):
        self.assertVocabularyLen("imio.smartweb.vocabulary.GalleryMode", 2)

    def test_category_and_topics_vocabulary(self):
        self.assertVocabularyLen(
            "imio.smartweb.vocabulary.FilteredCategoryAndTopics", 0
        )

        record = {
            "emploi-mobility": "Emploie dans la mobilité",
            "presse-social": "Presse Sociale",
            "reglement-culture": "Reglement Culture",
        }

        api.portal.set_registry_record(
            name="smartweb.category_and_topics_vocabulary", value=record
        )
        self.assertVocabularyLen(
            "imio.smartweb.vocabulary.FilteredCategoryAndTopics", 3
        )

    @requests_mock.Mocker()
    def test_remote_contact_categories(self, m):
        json_contact_category_raw_mock = get_json(
            "resources/json_contact_category_raw_mock.json"
        )
        with patch(
            "imio.smartweb.core.vocabularies.get_wca_token", return_value="kamoulox"
        ):
            url = f"{config.DIRECTORY_URL}/@vocabularies/collective.taxonomy.contact_category"
            m.get(url, text=json.dumps(json_contact_category_raw_mock))
            self.assertVocabularyLen("imio.smartweb.vocabulary.DirectoryCategories", 25)
            vocabulary = get_vocabulary("imio.smartweb.vocabulary.DirectoryCategories")
            self.assertEqual(
                vocabulary.getTermByToken("cho96vl9ox").title,
                "Commerces et entreprises",
            )

    @requests_mock.Mocker()
    def test_remote_events_types(self, m):
        json_events_types_raw_mock = get_json(
            "resources/json_events_types_raw_mock.json"
        )
        with patch(
            "imio.smartweb.core.vocabularies.get_wca_token", return_value="kamoulox"
        ):
            url = f"{config.EVENTS_URL}/@vocabularies/imio.events.vocabulary.EventTypes"
            m.get(url, text=json.dumps(json_events_types_raw_mock))
            self.assertVocabularyLen("imio.smartweb.vocabulary.EventsTypes", 2)
            vocabulary = get_vocabulary("imio.smartweb.vocabulary.EventsTypes")
            self.assertEqual(
                vocabulary.getTermByToken("activity").title,
                "Activité (extrascolaire, sport, atelier et cours, etc.)",
            )

    @requests_mock.Mocker()
    @freeze_time("2021-11-15")
    def test_events_from_entity(self, m):
        json_entities_raw_mock = get_json(
            "resources/json_events_entities_raw_mock.json"
        )
        url = f"{config.EVENTS_URL}/@search?UID=7c69f9a738ec497c819725c55888ee31"
        m.get(url, text=json.dumps(json_entities_raw_mock))
        json_agendas_raw_mock = get_json("resources/json_events_agendas_raw_mock.json")
        url = f"{config.EVENTS_URL}/imio-events-entity/@search?portal_type=imio.events.Agenda&sort_on=sortable_title&b_size=1000000&metadata_fields=UID"
        m.get(url, text=json.dumps(json_agendas_raw_mock))
        url = f"{config.EVENTS_URL}/@search?selected_agendas=64f4cbee9a394a018a951f6d94452914&selected_agendas=96d3e3299dc74386943e12c4f4fd0b8a&portal_type=imio.events.Event&metadata_fields=category_title&metadata_fields=topics&metadata_fields=start&metadata_fields=end&metadata_fields=has_leadimage&metadata_fields=breadcrumb&metadata_fields=UID&event_dates.query=2021-11-15&event_dates.range=min&b_size=1000000"
        json_rest_events = get_json("resources/json_rest_events_with_breadcrumbs.json")
        m.get(url, text=json.dumps(json_rest_events))
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.EventsFromEntity")
        self.assertEqual(
            vocabulary.getTermByToken("97902f2e26774a369035117d56381a2a").title,
            "Belleville » Accueil temps libre » Journée de l'ATL",
        )

    @requests_mock.Mocker()
    def test_news_from_entity(self, m):
        json_entities_raw_mock = get_json("resources/json_news_entities_raw_mock.json")
        url = f"{config.NEWS_URL}/@search?UID=7c69f9a738ec497c819725c55888ee32"
        m.get(url, text=json.dumps(json_entities_raw_mock))
        json_newsfolders_raw_mock = get_json(
            "resources/json_news_newsfolder_raw_mock.json"
        )
        url = f"{config.NEWS_URL}/imio-news-entity/@search?portal_type=imio.news.NewsFolder&sort_on=sortable_title&b_size=1000000&metadata_fields=UID"
        m.get(url, text=json.dumps(json_newsfolders_raw_mock))
        url = f"{config.NEWS_URL}/@search?selected_news_folders=64f4cbee9a394a018a951f6d94452914&selected_news_folders=96d3e3299dc74386943e12c4f4fd0b8a&portal_type=imio.news.NewsItem&metadata_fields=category_title&metadata_fields=topics&metadata_fields=has_leadimage&metadata_fields=breadcrumb&metadata_fields=UID&b_size=1000000"
        json_rest_news = get_json("resources/json_rest_news.json")
        m.get(url, text=json.dumps(json_rest_news))
        vocabulary = get_vocabulary("imio.smartweb.vocabulary.NewsItemsFromEntity")
        self.assertEqual(
            vocabulary.getTermByToken("bfe2b4391a0f4a8db6d8b7fed63d1c4a").title,
            "belleville >> commune >> Restauration de la Bibliothèque",
        )

    @patch("imio.smartweb.core.vocabularies.get_iadeliberation_url_from_registry")
    @requests_mock.Mocker()
    def test_remote_iadeliberations_institutions(self, m_url, m):
        json_institutions_raw_mock = get_json(
            "resources/json_iadeliberations_institutions.json"
        )
        m_url.return_value = "https://conseil.staging.imio.be"
        url_institutions = f"{m_url.return_value}/@search?portal_type=Institution&metadata_fields=UID&sort_on=sortable_title"
        m.get(url_institutions, text=json.dumps(json_institutions_raw_mock))
        self.assertVocabularyLen(
            "imio.smartweb.vocabulary.IADeliberationsInstitutions", 6
        )
        vocabulary = get_vocabulary(
            "imio.smartweb.vocabulary.IADeliberationsInstitutions"
        )
        self.assertEqual(
            vocabulary.getTerm("https://conseil.staging.imio.be/waremme").title,
            "Waremme",
        )

    @patch("imio.smartweb.core.vocabularies.get_value_from_registry")
    @patch("imio.smartweb.core.vocabularies.get_iadeliberation_url_from_registry")
    @requests_mock.Mocker()
    def test_remote_iadeliberations_publications(self, m_url, m_institution, m):
        json_institutions_raw_mock = get_json(
            "resources/json_iadeliberations_institutions.json"
        )
        m_url.return_value = "https://conseil.staging.imio.be"
        m_institution.return_value = "https://conseil.staging.imio.be/liege"

        url_institutions = (
            f"{m_url.return_value}/@search?portal_type=Institution&metadata_fields=UID"
        )
        m.get(url_institutions, text=json.dumps(json_institutions_raw_mock))

        json_publications_raw_mock = get_json(
            "resources/json_iadeliberations_publications.json"
        )

        url_institution = m_institution.return_value

        # ❶ liste des publications (avec tous les params additionnels)
        m.get(
            re.compile(
                rf"{re.escape(url_institution)}/@search\?portal_type=Publication.*"
            ),
            json=json_publications_raw_mock,
        )

        # ❷ résolution du titre par UID (appelée par getTerm)
        uid = "1eb1d97e162a4fe4be802ccd812fa180"
        m.get(
            f"{url_institution}/@search?UID={uid}&metadata_fields=title&b_size=1",
            json={
                "items": [
                    {
                        "title": "Autorisation de déroger temporairement aux normes de bruit - Fête de la Musique 2023"
                    }
                ]
            },
        )

        # Récupère la factory (qui retourne ta source IQuerySource)
        vf = getUtility(
            IVocabularyFactory,
            name="imio.smartweb.vocabulary.IADeliberationsPublications",
        )
        vocab = vf(self.portal)

        # Au lieu de assertVocabularyLen(...), appelle search()
        results = vocab.search("musique")  # ou un terme présent dans ton JSON
        # Vérifie qu’on a des résultats filtrés
        self.assertTrue(any(t.value == uid for t in results))

        # Vérifie la résolution du titre via getTerm (édition)
        self.assertEqual(
            vocab.getTerm(uid).title,
            "Autorisation de déroger temporairement aux normes de bruit - Fête de la Musique 2023",
        )
