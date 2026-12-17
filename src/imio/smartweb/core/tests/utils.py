# -*- coding: utf-8 -*-

from collective.taxonomy import PATH_SEPARATOR
from collective.taxonomy.interfaces import ITaxonomy
from plone import api
from plone.memoize.ram import choose_cache
from zope.annotation.interfaces import IAnnotations
from zope.component import getUtility

import json
import os

IADELIBERATIONS_URL = "https://conseil.staging.imio.be"
INSTITUTION_URL = f"{IADELIBERATIONS_URL}/waremme"

# "imio.smartweb.SectionContact",
# "imio.smartweb.SectionEvents",
# "imio.smartweb.SectionNews",
# "imio.smartweb.SectionSlide",


def get_sections_types(kw="type"):
    sections = [
        {
            "type": "imio.smartweb.SectionFiles",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionGallery",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionHTML",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionLinks",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionMap",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionPostit",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionSelections",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionText",
            "empty_section": True,
        },
        {
            "type": "imio.smartweb.SectionVideo",
            "empty_section": True,
        },
    ]
    if kw == "empty_section":
        return [
            section.get("type")
            for section in sections
            if section.get("empty_section") is True
        ]
    else:
        return [section.get("type") for section in sections]


def get_json(json_filename):
    with open(
        os.path.join(
            os.path.dirname(__file__),
            json_filename,
        ),
    ) as json_file:
        json_procedures_raw_mock = json.load(json_file)
        return json_procedures_raw_mock


def set_iadeliberations_institution(mocker):
    """Set the iA.Delib institution of the site, as the control panel does.

    The registry accepts only an institution that iA.Delib lists: `mocker`, a
    requests_mock Mocker, gives this list."""
    api.portal.set_registry_record("smartweb.iadeliberations_url", IADELIBERATIONS_URL)
    mocker.get(
        f"{IADELIBERATIONS_URL}/@search?portal_type=Institution",
        json=get_json("resources/json_iadeliberations_institutions.json"),
    )
    api.portal.set_registry_record(
        "smartweb.iadeliberations_institution", INSTITUTION_URL
    )


def get_html(html_filename):
    with open(
        os.path.join(
            os.path.dirname(__file__),
            html_filename,
        ),
    ) as html_file:
        html_raw_mock = html_file.read()
        return html_raw_mock


def clear_cache(request):
    annotations = IAnnotations(request)
    del annotations["plone.memoize"]


def rename_term(identifier, label, language="fr", name="page_category"):
    """Rename a top level term of a taxonomy, as the taxonomy editor does"""
    utility = getUtility(ITaxonomy, name="collective.taxonomy.{}".format(name))
    items = [
        (PATH_SEPARATOR + label if term == identifier else path, term)
        for path, term in utility.data[language].items()
    ]
    utility.update(language, items, True)


def clear_ram_cache():
    """ITaxonomy.inverted_data is cached on the commit time of the data, which
    the test transaction does not change: a renamed term would leak into the
    next tests"""
    choose_cache("collective.taxonomy.utility.inverted_data").ramcache.invalidateAll()


def clear_procedures_cache():
    """The e-guichet procedures are cached 5 minutes: without this, the
    procedures mocked by a test leak into the next tests"""
    choose_cache(
        "imio.smartweb.core.vocabularies._get_procedures"
    ).ramcache.invalidateAll()


def make_named_image(filename="plone.png"):
    path = os.path.join(os.path.dirname(__file__), f"resources/{filename}")
    with open(path, "rb") as f:
        image_data = f.read()
    return {"filename": filename, "data": image_data}


class FakeResponse:
    status_code = 404
    headers = {}
    text = "{}"

    def __init__(self, status_code=None, headers=None):
        if status_code:
            self.status_code = status_code
        if headers:
            self.headers = headers

    def json(self):
        return json.loads(self.text)


_span_exporter = None


def span_exporter():
    """An emptied in-memory exporter that receives the finished spans.

    The tracer provider can be set once per process only: the first call sets it.
    """
    global _span_exporter
    if _span_exporter is None:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )

        _span_exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(_span_exporter))
        trace.set_tracer_provider(provider)
    _span_exporter.clear()
    return _span_exporter
