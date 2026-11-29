import base64
import datetime
import inspect
import json
from decimal import Decimal
from io import BytesIO
from unittest import mock
from urllib.parse import urlencode

from ajax_helpers.mixins import AjaxHelpers
from django.contrib.auth.models import AnonymousUser
from django.db.models import Count, Q
from django.db.models.functions import Upper
from django.http import QueryDict
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils.html import format_html
from django_menus.menu import HtmlMenu
from openpyxl import load_workbook

from datatable_examples.column_docs import ALIAS_COLUMNS, COLUMN_SECTIONS, documented_columns
from datatable_examples.models import Company, Payment, Person, Tags
from datatable_examples.views.reference import ColumnReference
from django_datatables import columns as columns_module
from datatable_examples.views.server_side import (JsonBooleanColumn, ServerSideJsonColumn,
                                                  ServerSidePagination, ServerSideTagFilter,
                                                  ServerSideTotalsFilter)
from django_datatables.columns import ManyToManyColumn
from django_datatables.columns import (ColumnLink, DatatableColumn, DateColumn, DateTimeColumn, TickColumn,
                                       LocaleCurrencyColumn, ExcelDatatableColumn, CurrencyColumn,
                                       CurrencyPenceColumn, MultiCurrencyColumn, ZeroPenceColumn, MonthColumn,
                                       YearMonthColumn, AlignColumnLink, ViewLink, SelectColumn,
                                       MultiMenuColumnBase, DatatableColumnError, ChoiceColumn, MenuColumn,
                                       TextFieldColumn, ColumnBase)
from django_datatables.columns import JsonBooleanColumn as LibraryJsonBooleanColumn
from django_datatables.filters import DatatableFilter
from django_datatables.datatables import DatatableTable, DatatableView
from django_datatables.datatables.datatable_error import DatatableError
from django_datatables.filters import PythonPivotFilter
from django_datatables.datatables.server_side import ServerSideTable
from django_datatables.datatables.datatable_table import HorizontalTable
from django_datatables.column_visibility.modals import ColumnForm
from django_datatables.escaping import page_cell
from django_datatables.reorder_datatable import OrderedDatatable
from django_datatables.downloads.excel_download import ExcelDownload
from django_datatables.server_side_filters import (ServerDateFilter, ServerPivotFilter, ServerSelect2Filter,
                                                   ServerTagFilter, ServerTotalsFilter, ServerValuesFilter)


def make_data():
    acme = Company.objects.create(name='Acme')
    beta = Company.objects.create(name='Beta')
    blank = Company.objects.create(name='')
    Person.objects.create(company=acme, first_name='Alice', surname='Smith', title=0,
                          date_entered=datetime.date(2020, 1, 10), options={'newsletter': True})
    Person.objects.create(company=acme, first_name='Bob', surname='Jones', title=1,
                          date_entered=datetime.date(2020, 6, 15), options={'newsletter': False})
    Person.objects.create(company=beta, first_name='Carol', surname='Brown', title=0,
                          date_entered=datetime.date(2021, 3, 1))  # no newsletter key
    Person.objects.create(company=blank, first_name='Dave', surname='Green', title=None,
                          date_entered=datetime.date(2021, 12, 31), options={'newsletter': True})
    red = Tags.objects.create(tag='Red')
    blue = Tags.objects.create(tag='Blue')
    red.company.add(acme, beta)
    blue.company.add(acme)
    Payment.objects.create(company=acme, date=datetime.date(2023, 1, 1), amount=100)
    Payment.objects.create(company=acme, date=datetime.date(2023, 2, 1), amount=50)
    Payment.objects.create(company=beta, date=datetime.date(2023, 3, 1), amount=200)
    return acme, beta, blank


def make_table():
    table = ServerSideTable('serverside', model=Person)
    table.add_columns('id', 'first_name', 'surname', 'company__name', 'title_model', 'date_entered')
    return table


def make_edit_table(*edit_fields):
    """A table whose edit_fields make a column added to it editable in place."""
    table = DatatableTable('editing', model=Person)
    table.edit_fields = list(edit_fields) if edit_fields else ['title']
    return table


def make_company_table():
    table = ServerSideTable('companies', model=Company)
    table.add_columns(
        'id',
        'name',
        ManyToManyColumn(column_name='CompanyTags', field='tags__tag', model=Company, html='%1%'),
    )
    return table


def make_custom_tag_table():
    # The 'TagList' column defined in Company.Datatable is a plain DatatableColumn
    # that builds its tag ids in setup_results — it has no ORM field.
    table = ServerSideTable('companies', model=Company)
    table.add_columns('id', 'name', 'TagList')
    return table


def make_json_table():
    # The newsletter column renders options['newsletter'] in row_result, so
    # its value is invisible to the ORM without an explicit field= path.
    table = ServerSideTable('json', model=Person)
    table.add_columns('id', 'first_name', JsonBooleanColumn(column_name='newsletter', json_key='newsletter'))
    return table


class ServerFilterTestCase(TestCase):

    def setUp(self):
        make_data()
        self.table = make_table()

    def get_filter(self, filter_type, column):
        self.table.add_js_filters(filter_type, column)
        return self.table.js_filter_list[-1]

    def names(self, queryset):
        return sorted(r['first_name'] for r in queryset)


class TestFilterSubstitution(ServerFilterTestCase):

    def test_server_classes_substituted(self):
        self.assertIsInstance(self.get_filter('pivot', 'title_model'), ServerPivotFilter)
        self.assertIsInstance(self.get_filter('select2', 'company__name'), ServerSelect2Filter)
        self.assertIsInstance(self.get_filter('date', 'date_entered'), ServerDateFilter)

    def test_tag_and_totals_substituted(self):
        table = make_company_table()
        table.add_js_filters('tag', 'CompanyTags')
        self.assertIsInstance(table.js_filter_list[-1], ServerTagFilter)
        self.table.add_js_filters('totals', 'company__name', sum_column='title_model')
        self.assertIsInstance(self.table.js_filter_list[-1], ServerTotalsFilter)

    def test_unsupported_type_raises(self):
        with self.assertRaises(DatatableError):
            self.table.add_js_filters('expand', 'company__name')

    def test_tag_on_non_m2m_column_skipped(self):
        # The base add_js_filters swallows the DatatableError raised by
        # ServerTagFilter for columns that are not ManyToManyColumns.
        self.table.add_js_filters('tag', 'company__name')
        self.assertEqual(self.table.js_filter_list, [])

    def test_tag_with_explicit_field_on_custom_column(self):
        table = make_custom_tag_table()
        table.add_js_filters('tag', 'TagList', field='tags__pk')
        self.assertIsInstance(table.js_filter_list[-1], ServerTagFilter)

    def test_tag_with_bad_field_path_skipped(self):
        table = make_custom_tag_table()
        table.add_js_filters('tag', 'TagList', field='nonexistent__pk')
        self.assertEqual(table.js_filter_list, [])

    def test_pivot_with_json_key_field(self):
        table = make_json_table()
        table.add_js_filters('pivot', 'newsletter', field='options__newsletter')
        self.assertIsInstance(table.js_filter_list[-1], ServerPivotFilter)

    def test_pivot_with_bad_json_root_skipped(self):
        table = make_json_table()
        table.add_js_filters('pivot', 'newsletter', field='nonexistent__newsletter')
        self.assertEqual(table.js_filter_list, [])

    def test_totals_without_sum_column_skipped(self):
        self.table.add_js_filters('totals', 'company__name')
        self.assertEqual(self.table.js_filter_list, [])

    def test_totals_with_non_orm_sum_column_skipped(self):
        # FullName has a multi-field list as its field so it cannot be summed.
        self.table.add_columns('FullName')
        self.table.add_js_filters('totals', 'company__name', sum_column='FullName')
        self.assertEqual(self.table.js_filter_list, [])

    def test_calculated_column_skipped(self):
        # FullName has a multi-field list as its field; the base add_js_filters
        # swallows the DatatableError so the filter is silently skipped.
        self.table.add_columns('FullName')
        self.table.add_js_filters('pivot', 'FullName')
        self.assertEqual(self.table.js_filter_list, [])


class TestValuesFilter(ServerFilterTestCase):

    def test_in_list_with_choice_labels(self):
        js_filter = self.get_filter('pivot', 'title_model')
        result = js_filter.apply_filter(self.table.get_query(), {'values': ['Mr']})
        self.assertEqual(self.names(result), ['Alice', 'Carol'])

    def test_null_on_int_field(self):
        js_filter = self.get_filter('pivot', 'title_model')
        result = js_filter.apply_filter(self.table.get_query(), {'values': ['null']})
        self.assertEqual(self.names(result), ['Dave'])

    def test_null_on_char_field_includes_empty_string(self):
        js_filter = self.get_filter('select2', 'company__name')
        result = js_filter.apply_filter(self.table.get_query(), {'values': ['null']})
        self.assertEqual(self.names(result), ['Dave'])

    def test_empty_selection_returns_no_rows(self):
        js_filter = self.get_filter('pivot', 'title_model')
        result = js_filter.apply_filter(self.table.get_query(), {'values': []})
        self.assertEqual(result.count(), 0)

    def test_missing_values_is_passthrough(self):
        js_filter = self.get_filter('pivot', 'title_model')
        result = js_filter.apply_filter(self.table.get_query(), {})
        self.assertEqual(result.count(), 4)


class TestFacets(ServerFilterTestCase):

    def test_counts_and_labels(self):
        js_filter = self.get_filter('pivot', 'title_model')
        base = self.table.get_query()
        filtered = base.filter(company__name='Acme')
        facets = js_filter.get_facets(base, filtered)
        self.assertEqual(facets, {'Mr': [1, 2], 'Mrs': [1, 1], 'null': [0, 1]})

    def test_char_facets(self):
        js_filter = self.get_filter('select2', 'company__name')
        base = self.table.get_query()
        facets = js_filter.get_facets(base, base)
        self.assertEqual(facets, {'Acme': [2, 2], 'Beta': [1, 1], 'null': [1, 1]})

    def test_max_facet_values_overflow(self):
        js_filter = self.get_filter('select2', 'company__name')
        js_filter.max_facet_values = 1
        base = self.table.get_query()
        self.assertIsNone(js_filter.get_facets(base, base))


class TestDateFilter(ServerFilterTestCase):

    def test_range_is_strict(self):
        js_filter = self.get_filter('date', 'date_entered')
        base = self.table.get_query()
        result = js_filter.apply_filter(base, {'after': '10/01/2020', 'before': '01/03/2021'})
        # Boundary dates are excluded (matches the client filter's > / <).
        self.assertEqual(self.names(result), ['Bob'])

    def test_malformed_dates_ignored(self):
        js_filter = self.get_filter('date', 'date_entered')
        base = self.table.get_query()
        result = js_filter.apply_filter(base, {'after': 'garbage', 'before': ''})
        self.assertEqual(result.count(), 4)


class TestTagFilter(TestCase):
    """ServerTagFilter on a reverse M2M (Tags.company -> Company).

    Data: Acme has Red + Blue, Beta has Red, the blank-name company is
    untagged.
    """

    def setUp(self):
        make_data()
        self.table = make_company_table()
        self.table.add_js_filters('tag', 'CompanyTags')
        self.js_filter = self.table.js_filter_list[-1]

    def names(self, queryset):
        return sorted(r['name'] for r in queryset)

    def apply(self, **state):
        return self.js_filter.apply_filter(self.table.get_query(), state)

    def test_field_path_reverse_m2m(self):
        self.assertEqual(self.js_filter.field, 'tags__pk')

    def test_include_is_or(self):
        self.assertEqual(self.names(self.apply(include=['Red'])), ['Acme', 'Beta'])

    def test_include_no_duplicate_rows(self):
        # Acme matches both tags; distinct() keeps it to one row.
        result = self.apply(include=['Red', 'Blue'])
        self.assertEqual(self.names(result), ['Acme', 'Beta'])

    def test_required_is_and(self):
        self.assertEqual(self.names(self.apply(required=['Red', 'Blue'])), ['Acme'])

    def test_exclude_drops_any_match(self):
        self.assertEqual(self.names(self.apply(exclude=['Blue'])), ['', 'Beta'])

    def test_include_null_matches_untagged(self):
        self.assertEqual(self.names(self.apply(include=['null'])), [''])

    def test_exclude_null_drops_untagged(self):
        self.assertEqual(self.names(self.apply(exclude=['null'])), ['Acme', 'Beta'])

    def test_empty_state_is_passthrough(self):
        self.assertEqual(self.apply(include=[], required=[], exclude=[]).count(), 3)

    def test_facets_count_distinct_parents(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base)
        self.assertEqual(facets, {'Red': [2, 2], 'Blue': [1, 1], 'null': [1, 1]})

    def test_facets_filtered_side(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base.filter(name='Acme'))
        self.assertEqual(facets, {'Red': [1, 2], 'Blue': [1, 1], 'null': [0, 1]})

    def test_facets_after_tag_filter_use_fresh_join(self):
        # A queryset filtered on the tag path must still count ALL tags of
        # the matching rows, not just the tags that matched the filter.
        base = self.table.get_query()
        filtered = self.js_filter.apply_filter(base, {'include': ['Red']})
        facets = self.js_filter.get_facets(base, filtered)
        self.assertEqual(facets, {'Red': [2, 2], 'Blue': [1, 1], 'null': [0, 1]})


class TestTagFilterCustomColumn(TestCase):
    """ServerTagFilter with field= on a custom DatatableColumn tag column.

    The 'TagList' column in Company.Datatable builds its tag ids in
    setup_results and carries no ORM field, so the path from Company to the
    tag pks is passed explicitly with field='tags__pk'.
    """

    def setUp(self):
        make_data()
        self.table = make_custom_tag_table()
        self.table.add_js_filters('tag', 'TagList', field='tags__pk')
        self.js_filter = self.table.js_filter_list[-1]

    def names(self, queryset):
        return sorted(r['name'] for r in queryset)

    def apply(self, **state):
        return self.js_filter.apply_filter(self.table.get_query(), state)

    def test_field_is_explicit_path(self):
        self.assertEqual(self.js_filter.field, 'tags__pk')

    def test_include_by_label(self):
        self.assertEqual(self.names(self.apply(include=['Red'])), ['Acme', 'Beta'])

    def test_required_is_and(self):
        self.assertEqual(self.names(self.apply(required=['Red', 'Blue'])), ['Acme'])

    def test_exclude_drops_any_match(self):
        self.assertEqual(self.names(self.apply(exclude=['Blue'])), ['', 'Beta'])

    def test_include_null_matches_untagged(self):
        self.assertEqual(self.names(self.apply(include=['null'])), [''])

    def test_stale_label_matches_nothing(self):
        # A label not in the lookup must not raise from a non-numeric pk query.
        self.assertEqual(self.apply(include=['NoSuchTag']).count(), 0)

    def test_facets_use_labels(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base)
        self.assertEqual(facets, {'Red': [2, 2], 'Blue': [1, 1], 'null': [1, 1]})


class TestJsonKeyPivotFilter(TestCase):
    """ServerPivotFilter on a JSON-field key with a choices= label map.

    Data: Alice and Dave have newsletter=true, Bob newsletter=false, Carol
    has no newsletter key at all.  choices= folds False and the missing key
    into the 'No' label, matching the column's row_result.
    """

    def setUp(self):
        make_data()
        self.table = make_json_table()
        self.table.add_js_filters('pivot', 'newsletter', field='options__newsletter',
                                  choices={True: 'Yes', False: 'No', None: 'No'})
        self.js_filter = self.table.js_filter_list[-1]

    def names(self, queryset):
        return sorted(r['first_name'] for r in queryset)

    def apply(self, values):
        return self.js_filter.apply_filter(self.table.get_query(), {'values': values})

    def test_field_is_json_path(self):
        self.assertEqual(self.js_filter.field, 'options__newsletter')

    def test_include_yes(self):
        self.assertEqual(self.names(self.apply(['Yes'])), ['Alice', 'Dave'])

    def test_no_matches_false_and_missing_key(self):
        self.assertEqual(self.names(self.apply(['No'])), ['Bob', 'Carol'])

    def test_yes_and_no_match_all(self):
        self.assertEqual(self.apply(['Yes', 'No']).count(), 4)

    def test_empty_selection_returns_no_rows(self):
        self.assertEqual(self.apply([]).count(), 0)

    def test_unknown_label_matches_nothing(self):
        self.assertEqual(self.apply(['Maybe']).count(), 0)

    def test_facets_fold_missing_key_into_label(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base)
        self.assertEqual(facets, {'Yes': [2, 2], 'No': [2, 2]})

    def test_facets_filtered_side(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base.filter(company__name='Acme'))
        self.assertEqual(facets, {'Yes': [1, 2], 'No': [1, 2]})


class TestTotalsFilter(TestCase):
    """ServerTotalsFilter summing Person.title (nullable) per company."""

    def setUp(self):
        make_data()
        self.table = make_table()
        self.table.add_js_filters('totals', 'company__name', sum_column='title_model')
        self.js_filter = self.table.js_filter_list[-1]

    def test_facets_are_sums(self):
        base = self.table.get_query()
        facets = self.js_filter.get_facets(base, base)
        # Acme: 0 + 1, Beta: 0, blank company: Sum(None) -> 0.
        self.assertEqual(facets, {'Acme': [1, 1], 'Beta': [0, 0], 'null': [0, 0]})

    def test_apply_filter_matches_pivot(self):
        result = self.js_filter.apply_filter(self.table.get_query(), {'values': ['Acme']})
        self.assertEqual(sorted(r['first_name'] for r in result), ['Alice', 'Bob'])

    def test_max_facet_values_overflow(self):
        self.js_filter.max_facet_values = 1
        base = self.table.get_query()
        self.assertIsNone(self.js_filter.get_facets(base, base))

    def test_facet_value_coercion(self):
        self.assertEqual(self.js_filter._facet_value({'_facet_count': None}), 0)
        self.assertEqual(self.js_filter._facet_value({'_facet_count': Decimal('1.5')}), 1.5)
        self.assertIsInstance(self.js_filter._facet_value({'_facet_count': Decimal('1.5')}), float)
        self.assertEqual(self.js_filter._facet_value({'_facet_count': 7}), 7)


class TestServerSideViewAttribute(TestCase):
    """server_side = True on the view makes the default add_tables create a ServerSideTable."""

    def test_default_add_tables_uses_server_side_table(self):
        view = ServerSidePagination()
        view.add_tables()
        self.assertIsInstance(view.tables['serversidepagination'], ServerSideTable)

    def test_client_side_default_unchanged(self):
        class ClientView(DatatableView):
            model = Person

        view = ClientView()
        view.add_tables()
        table = view.tables['clientview']
        self.assertIsInstance(table, DatatableTable)
        self.assertNotIsInstance(table, ServerSideTable)

    def test_explicit_table_class_overrides_attribute(self):
        class MixedView(DatatableView):
            model = Person
            server_side = True

        view = MixedView()
        view.add_table('client_table', model=Person, table_class=DatatableTable)
        self.assertNotIsInstance(view.tables['client_table'], ServerSideTable)


class TestTableWaitsForDataTables(TestCase):
    """The table is drawn hidden until DataTables builds it, so its header and footer rows never show unstyled, one
    under the other, while the page waits for the script that builds it."""

    def test_the_table_is_drawn_pending(self):
        class ClientView(DatatableView):
            model = Person

            def setup_table(self, table):
                table.add_columns('id', 'first_name')

        view = ClientView()
        view.request = RequestFactory().get('/')
        view.add_tables()
        view.setup_table(view.tables['clientview'])
        html = view.tables['clientview'].render()
        tag = html[html.index('<table id="clientview"'):]
        self.assertIn('datatable-pending', tag[:tag.index('>')])
        # The loading message is the element straight before it, which is what its stylesheet rule keys on.
        loading = html[:html.index('<table id="clientview"')]
        self.assertTrue(loading.endswith('Loading&hellip;</div></div>'), loading[-200:])
        self.assertIn('<div class="datatable-loading" role="status">', loading[-300:])

    def test_the_stylesheet_hides_only_a_table_still_waiting(self):
        from pathlib import Path

        import django_datatables

        css = (Path(django_datatables.__file__).parent / 'static/django_datatables/css/datatables.css').read_text()
        rule = css[css.index('table.datatable-pending:not(.dataTable) {'):]
        self.assertIn('visibility: hidden', rule[:rule.index('}')])

    def test_the_loading_message_shows_only_before_a_pending_table(self):
        from pathlib import Path

        import django_datatables

        css = (Path(django_datatables.__file__).parent / 'static/django_datatables/css/datatables.css').read_text()
        self.assertRegex(css, r'\.datatable-loading\s*\{\s*display:\s*none;')
        self.assertIn('.datatable-loading:has(+ table.datatable-pending:not(.dataTable))', css)

    def test_the_class_comes_off_once_set_up_whatever_happened(self):
        """A table whose set-up throws must not stay hidden under a message that never goes."""
        class ClientView(DatatableView):
            model = Person

            def setup_table(self, table):
                table.add_columns('id', 'first_name')

        view = ClientView()
        view.request = RequestFactory().get('/')
        view.add_tables()
        view.setup_table(view.tables['clientview'])
        html = view.tables['clientview'].render()
        script = html[html.index('$(document).ready('):]
        self.assertLess(script.index('try {'), script.index('new django_datatables.PythonTable('))
        finally_block = script[script.index('} finally {'):]
        self.assertIn("$('#clientview').removeClass('datatable-pending');", finally_block[:300])


class TestBaseQuerysetHook(TestCase):
    """base_queryset() lets a table start from an annotated queryset whose annotations then
    behave as plain fields: in the row data, for ordering, and for the server-side filters."""

    def setUp(self):
        make_data()

    def test_default_is_the_model_manager(self):
        table = DatatableTable('people', model=Person)
        self.assertIs(table.base_queryset().model, Person)
        self.assertEqual(table.base_queryset().count(), Person.objects.count())

    def test_annotation_from_base_queryset_is_a_plain_field(self):
        class AnnotatedTable(ServerSideTable):
            def base_queryset(self):
                return Person.objects.annotate(company_upper=Upper('company__name'))

        table = AnnotatedTable('annotated', model=Person)
        table.add_columns('id', 'first_name', 'company_upper')
        rows = list(table.get_query())
        self.assertEqual(len(rows), Person.objects.count())
        for row in rows:
            person = Person.objects.select_related('company').get(pk=row['id'])
            self.assertEqual(row['company_upper'], person.company.name.upper())
        self.assertEqual(table._build_ordering({'order[0][column]': '2', 'order[0][dir]': 'desc'}),
                         ['-company_upper'])
        table.add_js_filters('pivot', 'company_upper')
        pivot = table.js_filter_list[-1]
        self.assertIsInstance(pivot, ServerPivotFilter)
        base = table.get_query()
        filtered = pivot.apply_filter(base, {'values': ['ACME']})
        self.assertEqual({r['company_upper'] for r in filtered}, {'ACME'})
        facets = pivot.get_facets(base, filtered)
        self.assertEqual(facets['ACME'][0], facets['ACME'][1])
        self.assertEqual(sum(v[1] for v in facets.values()), Person.objects.count())

    def test_count_filtered_hook(self):
        """The filtered-records count goes through _count_filtered so a table can cache it."""
        calls = []

        class CountingTable(ServerSideTable):
            def _count_filtered(self, queryset):
                calls.append(str(queryset.query))
                return 42

        table = CountingTable('counting', model=Person)
        table.add_columns('id', 'first_name', 'surname')
        table.search_fields = ['first_name']
        request = RequestFactory().get('/')
        post = {'draw': '2', 'start': '0', 'length': '10', 'search[value]': 'ali'}
        result = json.loads(table.get_server_side_json(request, table.get_query(), post))
        self.assertEqual(result['recordsFiltered'], 42)
        self.assertEqual(result['recordsTotal'], Person.objects.count())
        self.assertEqual(len(calls), 1)
        self.assertIn('ali', calls[0].lower())
        # without a search or filter the total is reused and the hook is not called
        result = json.loads(table.get_server_side_json(request, table.get_query(),
                                                       {'draw': '3', 'start': '0', 'length': '10'}))
        self.assertEqual(result['recordsFiltered'], Person.objects.count())
        self.assertEqual(len(calls), 1)


class TestDeferredFacets(TestCase):
    """deferred_facets keeps the GROUP BY queries out of the draw; a facets_only request returns them."""

    def setUp(self):
        make_data()
        self.request = RequestFactory().get('/')

    @staticmethod
    def make(deferred):
        class Table(ServerSideTable):
            deferred_facets = deferred

        table = Table('deferred', model=Person)
        table.add_columns('id', 'first_name', 'company__name')
        table.add_js_filters('pivot', 'company__name')
        return table

    def response(self, table, **post):
        data = {'draw': '1', 'start': '0', 'length': '10', **post}
        return json.loads(table.get_server_side_json(self.request, table.get_query(), data))

    def test_default_draw_carries_facets(self):
        table = self.make(False)
        self.assertNotIn('deferred_facets', table.table_options)
        self.assertIn('facets', self.response(table))

    def test_deferred_draw_has_rows_but_no_facets(self):
        table = self.make(True)
        self.assertTrue(table.table_options['deferred_facets'])
        result = self.response(table, need_facets='1')
        self.assertNotIn('facets', result)
        self.assertEqual(len(result['data']), Person.objects.count())

    def test_facets_only_request(self):
        result = self.response(self.make(True), facets_only='1')
        self.assertEqual(set(result), {'facets'})
        self.assertEqual(result['facets']['company__name'], {'Acme': [2, 2], 'Beta': [1, 1], 'null': [1, 1]})

    def test_facets_only_request_applies_the_js_filters(self):
        state = json.dumps({'company__name': {'values': ['Acme']}})
        result = self.response(self.make(True), facets_only='1', js_filter_state=state)
        self.assertEqual(result['facets']['company__name'], {'Acme': [2, 2], 'Beta': [0, 1], 'null': [0, 1]})

    def test_unfiltered_facets_skip_the_second_group_by(self):
        table = self.make(True)
        base = table.get_query()
        with self.assertNumQueries(1):
            facets = table.js_filter_list[-1].get_facets(base, base)
        self.assertEqual(facets, {'Acme': [2, 2], 'Beta': [1, 1], 'null': [1, 1]})


class TestServerSideResponse(TestCase):
    """Simulated DataTables requests through the demo view."""

    def setUp(self):
        make_data()
        self.factory = RequestFactory()

    def post(self, **extra):
        data = {'datatable_data': '1', 'table_id': 'serversidepagination', 'start': '0', 'length': '10',
                'draw': '1'}
        data.update(extra)
        request = self.factory.post('/server-side/pagination', data, HTTP_USER_AGENT='test')
        request.user = AnonymousUser()
        response = ServerSidePagination.as_view()(request)
        return json.loads(response.content)

    def test_first_draw_returns_facets(self):
        result = self.post(draw='1')
        self.assertEqual(result['recordsTotal'], 4)
        self.assertIn('company__name', result['facets'])
        self.assertIn('title_model', result['facets'])
        self.assertNotIn('date_entered', result['facets'])

    def test_later_draw_skips_facets_unless_requested(self):
        self.assertNotIn('facets', self.post(draw='2'))
        self.assertIn('facets', self.post(draw='2', need_facets='1'))

    def test_filter_state_changes_records_filtered(self):
        state = json.dumps({'title_model': {'type': 'pivot', 'values': ['Mr']}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(result['recordsTotal'], 4)
        self.assertEqual(result['facets']['company__name'], {'Acme': [1, 2], 'Beta': [1, 1], 'null': [0, 1]})

    def test_search_and_filter_compose(self):
        state = json.dumps({'title_model': {'type': 'pivot', 'values': ['Mr']}})
        result = self.post(js_filter_state=state, **{'search[value]': 'Carol'})
        self.assertEqual(result['recordsFiltered'], 1)

    def test_invalid_filter_state_ignored(self):
        result = self.post(js_filter_state='not json')
        self.assertEqual(result['recordsFiltered'], 4)

    def test_date_filter_applied(self):
        state = json.dumps({'date_entered': {'type': 'date', 'after': '01/01/2021', 'before': ''}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)

    def test_length_all_returns_every_row(self):
        # DataTables sends length=-1 for an "All" lengthMenu entry; a negative
        # slice bound would raise, so it must be treated as the page cap.
        result = self.post(length='-1')
        self.assertEqual(len(result['data']), 4)


class ServerSideViewTestCase(TestCase):
    view_class = None
    table_id = None
    url = '/'

    def setUp(self):
        make_data()
        self.factory = RequestFactory()

    def post(self, **extra):
        data = {'datatable_data': '1', 'table_id': self.table_id, 'start': '0', 'length': '10', 'draw': '1'}
        data.update(extra)
        request = self.factory.post(self.url, data, HTTP_USER_AGENT='test')
        request.user = AnonymousUser()
        response = self.view_class.as_view()(request)
        return json.loads(response.content)


class TestServerSideTagResponse(ServerSideViewTestCase):
    view_class = ServerSideTagFilter
    table_id = 'serversidetagfilter'
    url = '/server-side/tag-filter'

    def test_first_draw_returns_tag_facets(self):
        result = self.post(draw='1')
        self.assertEqual(result['recordsTotal'], 3)
        self.assertEqual(result['facets']['CompanyTags'], {'Red': [2, 2], 'Blue': [1, 1], 'null': [1, 1]})

    def test_tag_filter_state_applied(self):
        state = json.dumps({'CompanyTags': {'type': 'tag', 'include': ['Red'], 'required': [], 'exclude': []}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(result['recordsTotal'], 3)
        self.assertEqual(result['facets']['CompanyTags'], {'Red': [2, 2], 'Blue': [1, 1], 'null': [0, 1]})

    def test_tag_filter_no_duplicate_rows(self):
        state = json.dumps({'CompanyTags': {'type': 'tag', 'include': ['Red', 'Blue'],
                                            'required': [], 'exclude': []}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(len(result['data']), 2)


class TestServerSideTotalsResponse(ServerSideViewTestCase):
    view_class = ServerSideTotalsFilter
    table_id = 'serversidetotalsfilter'
    url = '/server-side/totals-filter'

    def test_first_draw_returns_sum_facets(self):
        result = self.post(draw='1')
        self.assertEqual(result['recordsTotal'], 3)
        self.assertEqual(result['facets']['company__name'], {'Acme': [150, 150], 'Beta': [200, 200]})

    def test_totals_filter_state_applied(self):
        state = json.dumps({'company__name': {'type': 'totals', 'values': ['Acme']}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(result['facets']['company__name'], {'Acme': [150, 150], 'Beta': [0, 200]})


class TestServerSideJsonResponse(ServerSideViewTestCase):
    view_class = ServerSideJsonColumn
    table_id = 'serversidejsoncolumn'
    url = '/server-side/json-column'

    def test_first_draw_returns_json_key_facets(self):
        result = self.post(draw='1')
        self.assertEqual(result['recordsTotal'], 4)
        self.assertEqual(result['facets']['newsletter'], {'Yes': [2, 2], 'No': [2, 2]})

    def test_json_filter_state_applied(self):
        state = json.dumps({'newsletter': {'type': 'pivot', 'values': ['No']}})
        result = self.post(js_filter_state=state)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(result['facets']['newsletter'], {'Yes': [0, 2], 'No': [2, 2]})

    def test_rendered_rows_match_filter(self):
        state = json.dumps({'newsletter': {'type': 'pivot', 'values': ['Yes']}})
        result = self.post(js_filter_state=state)
        self.assertEqual(sorted(row[1] for row in result['data']), ['Alice', 'Dave'])


class TestFilteredQuery(TestCase):
    """ServerSideTable.filtered_query rebuilds the queryset from a DataTables request state."""

    def setUp(self):
        make_data()
        self.table = make_table()

    def query(self, **state):
        return self.table.filtered_query(QueryDict(urlencode(state)))

    def test_no_state_returns_everything(self):
        self.assertEqual(self.query().count(), 4)

    def test_search_and_js_filter_compose(self):
        state = json.dumps({'title_model': {'type': 'pivot', 'values': ['Mr']}})
        self.table.add_js_filters('pivot', 'title_model')
        self.table.search_fields = ['first_name', 'surname', 'company__name']
        results = self.query(js_filter_state=state, **{'search[value]': 'Carol'})
        self.assertEqual([r['first_name'] for r in results], ['Carol'])

    def test_column_search_and_ordering(self):
        results = self.query(**{'columns[0][name]': 'company__name', 'columns[0][search][value]': 'acme',
                                'order[0][column]': '2', 'order[0][dir]': 'desc'})
        self.assertEqual([r['surname'] for r in results], ['Smith', 'Jones'])


class TestSavedStateWithoutARequest(TestCase):
    """A saved column order or visibility belongs to a user. A table whose view has no request -- the table a tree
    grid builds for its rows, an export, a test -- has none, and is built rather than failing in add_columns()."""

    class NoRequestView:
        pass

    def test_a_view_without_a_request_has_no_saved_state(self):
        table = DatatableTable('people', model=Person, view=self.NoRequestView())
        table.add_columns('id', 'first_name')
        self.assertEqual([c.column_name for c in table.columns], ['id', 'first_name'])
        self.assertIsNone(table.get_saved_state('_session'))

    def test_a_table_without_a_view_has_no_saved_state(self):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        self.assertIsNone(table.get_saved_state('_default'))

    def test_a_request_with_a_user_still_reads_theirs(self):
        view = self.NoRequestView()
        view.request = RequestFactory().get('/')
        view.request.user = AnonymousUser()
        table = DatatableTable('people', model=Person, view=view)
        table.add_columns('id', 'first_name')
        self.assertIsNone(table.get_saved_state('_session'))


def make_link_table(**link_kwargs):
    """Server-side table with a list-field ColumnLink (id -> URL, surname -> display).
    person_link is column index 2."""
    table = ServerSideTable('serverside', model=Person)
    table.add_columns(
        'id',
        'first_name',
        ColumnLink(column_name='person_link', field=['id', 'surname'],
                   url_name='column_visibility', **link_kwargs),
        'company__name',
    )
    return table


class TestSearchField(TestCase):
    """search_field / search / get_search_filter make complex columns (list-field links,
    calculated fields, custom Q) searchable and sortable server-side."""

    def setUp(self):
        make_data()

    def query(self, table, **state):
        return list(table.filtered_query(QueryDict(urlencode(state))))

    # ---- _search_paths / get_search_filter resolution ----

    def test_plain_field_is_searchable(self):
        table = make_link_table()
        col, _ = table.find_column('first_name')
        self.assertEqual(col._search_paths(), ['first_name'])
        self.assertIsNotNone(col.get_search_filter('a'))

    def test_calculated_column_not_searchable(self):
        col = DatatableColumn(column_name='_total', field='amount', model=Person)
        self.assertTrue(col.options.get('calculated'))
        self.assertEqual(col._search_paths(), [])
        self.assertIsNone(col.get_search_filter('x'))

    def test_list_field_columnlink_defaults_to_display_field(self):
        col, _ = make_link_table().find_column('person_link')
        self.assertEqual(col._search_paths(), ['surname'])

    def test_explicit_search_field_overrides_default(self):
        col, _ = make_link_table(search_field='first_name').find_column('person_link')
        self.assertEqual(col._search_paths(), ['first_name'])

    def test_search_field_false_disables(self):
        col, _ = make_link_table(search_field=False).find_column('person_link')
        self.assertEqual(col._search_paths(), [])
        self.assertIsNone(col.get_search_filter('smith'))

    def test_search_field_list_ors_icontains(self):
        col = DatatableColumn(column_name='name', field='surname',
                              search_field=['first_name', 'surname'], model=Person)
        self.assertEqual(col._search_paths(), ['first_name', 'surname'])
        # 'brown' matches surname Brown; 'bob' matches first_name Bob — proves the OR.
        self.assertEqual([p.first_name for p in Person.objects.filter(col.get_search_filter('brown'))],
                         ['Carol'])
        self.assertEqual([p.first_name for p in Person.objects.filter(col.get_search_filter('bob'))],
                         ['Bob'])

    def test_search_callable_returns_q(self):
        col = DatatableColumn(column_name='name', field='surname', model=Person,
                              search=lambda v: Q(first_name__icontains=v) | Q(surname__icontains=v))
        self.assertEqual([p.first_name for p in Person.objects.filter(col.get_search_filter('brown'))],
                         ['Carol'])

    def test_search_callable_dict_wrapped_in_q(self):
        col = DatatableColumn(column_name='name', field='surname', model=Person,
                              search=lambda v: {'first_name__iexact': v})
        q = col.get_search_filter('Bob')
        self.assertIsInstance(q, Q)
        self.assertEqual([p.first_name for p in Person.objects.filter(q)], ['Bob'])

    def test_relation_column_field_not_double_prefixed(self):
        col, _ = make_link_table().find_column('company__name')
        self.assertEqual(col._search_paths(), ['company__name'])

    # ---- search-box visibility (no_col_search auto-marking) ----

    def test_columnlink_search_box_shown(self):
        col, _ = make_link_table().find_column('person_link')
        self.assertNotEqual(col.options.get('no_col_search'), True)

    def test_search_field_false_hides_box(self):
        col, _ = make_link_table(search_field=False).find_column('person_link')
        self.assertTrue(col.options.get('no_col_search'))

    def test_callable_only_column_box_shown_but_not_sortable(self):
        # search_field=False removes the sortable path; the search= callable still
        # makes the column searchable (box shown).
        table = ServerSideTable('t', model=Person)
        table.add_columns(
            'id',
            DatatableColumn(column_name='name_search', field='surname', search_field=False,
                            search=lambda v: Q(surname__icontains=v)),
        )
        col, _ = table.find_column('name_search')
        self.assertNotEqual(col.options.get('no_col_search'), True)
        self.assertEqual(col._search_paths(), [])

    # ---- filtered_query end to end ----

    def test_columnlink_header_search_filters_display_field(self):
        results = self.query(make_link_table(),
                             **{'columns[0][name]': 'person_link', 'columns[0][search][value]': 'smith'})
        self.assertEqual([r['surname'] for r in results], ['Smith'])

    def test_explicit_search_field_used_in_header_search(self):
        results = self.query(make_link_table(search_field='first_name'),
                             **{'columns[0][name]': 'person_link', 'columns[0][search][value]': 'carol'})
        self.assertEqual([r['first_name'] for r in results], ['Carol'])

    def test_columnlink_ordering_sorts_by_display_field(self):
        results = self.query(make_link_table(), **{'order[0][column]': '2', 'order[0][dir]': 'desc'})
        self.assertEqual([r['surname'] for r in results], ['Smith', 'Jones', 'Green', 'Brown'])

    def test_search_callable_applied_in_header_search(self):
        table = ServerSideTable('t', model=Person)
        table.add_columns(
            'id',
            DatatableColumn(column_name='name_search', field='surname',
                            search=lambda v: Q(first_name__icontains=v) | Q(surname__icontains=v)),
        )
        # 'jones' hits the surname OR-branch (Bob Jones); no first_name matches.
        results = self.query(table,
                             **{'columns[0][name]': 'name_search', 'columns[0][search][value]': 'jones'})
        self.assertEqual([r['surname'] for r in results], ['Jones'])

    def test_global_search_includes_columnlink_display_field(self):
        # No search_fields set -> each column's get_search_filter builds the predicate.
        results = self.query(make_link_table(), **{'search[value]': 'brown'})
        self.assertEqual([r['surname'] for r in results], ['Brown'])


class TestPythonPivotFilter(TestCase):
    """PythonPivotFilter renders its fixed checkbox list from package templates."""

    @staticmethod
    def make_filter(filter_list):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        table.add_js_filters(PythonPivotFilter, 'first_name', filter_list=filter_list)
        return table.js_filter_list[-1]

    def test_renders_checkboxes_and_options(self):
        html = self.make_filter([('Active', 'active'), ('Other', 'other')]).render()
        self.assertIn('data-value="active"', html)
        self.assertIn('checked>Active', html)
        self.assertIn('["active", "other"]', html)
        self.assertIn('PythonPivotFilter', html)

    def test_values_are_url_encoded(self):
        html = self.make_filter([('New York', 'New York')]).render()
        self.assertIn('data-value="New%20York"', html)

    def test_option_json_cannot_close_script_tag(self):
        html = self.make_filter([('Bad', '</script>')]).render()
        self.assertNotIn('["</script>"]', html)
        self.assertIn('\\u003C/script>', html)

    def test_server_side_table_rejects_client_side_filter_class(self):
        table = ServerSideTable('people', model=Person)
        table.add_columns('id', 'first_name')
        with self.assertRaises(DatatableError):
            table.add_js_filters(PythonPivotFilter, 'first_name', filter_list=[('A', 'a')])


class TestServerSideExcelDownload(TestCase):
    """The download button posts the DataTables request state; the export covers the whole filtered dataset."""

    def setUp(self):
        make_data()
        self.factory = RequestFactory()

    def download(self, **state):
        data = {'column': 'get_excel', 'table_id': 'serversidepagination',
                'column_data': '[]', 'datatable_state': urlencode(state)}
        request = self.factory.post('/server-side/pagination', json.dumps(data), content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_USER_AGENT='test')
        request.user = AnonymousUser()
        response = ServerSidePagination.as_view()(request)
        commands = json.loads(response.content)
        save_file = next(c for c in commands if c['function'] == 'save_file')
        workbook = load_workbook(BytesIO(base64.b64decode(save_file['data'])))
        return list(workbook.active.values)

    def test_download_includes_all_rows_not_just_current_page(self):
        rows = self.download(start='0', length='2')
        self.assertEqual(len(rows), 5)  # header + all 4 people despite a 2-row page

    def test_download_applies_js_filters(self):
        state = json.dumps({'title_model': {'type': 'pivot', 'values': ['Mr']}})
        rows = self.download(js_filter_state=state)
        self.assertEqual(len(rows), 3)

    def test_download_applies_global_search(self):
        rows = self.download(**{'search[value]': 'Carol'})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][2], 'Brown')

    def test_download_applies_ordering(self):
        rows = self.download(**{'order[0][column]': '2', 'order[0][dir]': 'desc'})
        self.assertEqual([r[2] for r in rows[1:]], ['Smith', 'Jones', 'Green', 'Brown'])

    def test_link_column_exports_display_text(self):
        # person_link (column 3) is a list-field ColumnLink whose row_result is [id, surname];
        # the export must be the surname, not the repr of the pair.
        rows = self.download(**{'search[value]': 'Carol'})
        self.assertEqual(rows[1][3], 'Brown')


class ExcelStyleView(ExcelDownload, AjaxHelpers, DatatableView):
    """A hidden column in front of two styled columns."""

    model = Payment
    ajax_commands = ['column']

    @staticmethod
    def setup_table(table):
        table.add_columns(
            '.id',  # hidden, so dropped from the export
            'company__name',
            CurrencyColumn(column_name='amount', field='amount'),
            DateColumn(column_name='date', field='date'),
        )


class TestExcelStyles(TestCase):
    """xl_style must land on the cell its column actually wrote, which is not its index in
    table.columns once a hidden column has been dropped from the row."""

    def setUp(self):
        make_data()
        self.factory = RequestFactory()

    def download(self):
        data = {'column': 'get_excel', 'table_id': 'excelstyleview',
                'column_data': json.dumps(list(Payment.objects.values_list('id', flat=True)))}
        request = self.factory.post('/', json.dumps(data), content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_USER_AGENT='test')
        request.user = AnonymousUser()
        response = ExcelStyleView.as_view()(request)
        save_file = next(c for c in json.loads(response.content) if c['function'] == 'save_file')
        return load_workbook(BytesIO(base64.b64decode(save_file['data']))).active

    def test_hidden_column_is_not_exported(self):
        sheet = self.download()
        self.assertEqual([c.value for c in sheet[1]], ['Name', 'Amount', 'Date'])

    def test_styles_follow_their_own_column(self):
        sheet = self.download()
        for row in sheet.iter_rows(min_row=2):
            self.assertEqual(row[1].number_format, '#,##0.00_-')
            self.assertEqual(row[2].number_format, 'dd/mm/yyyy')

    def test_currency_and_date_export_as_values_not_text(self):
        sheet = self.download()
        for row in sheet.iter_rows(min_row=2):
            self.assertIsInstance(row[1].value, (int, float))  # a number, not '100.00'
            self.assertIsInstance(row[2].value, datetime.date)


class TestPortedColumns(TestCase):
    """Unit tests for the columns / helpers consolidated into the library."""

    def setUp(self):
        make_data()

    def test_date_column_render_and_excel(self):
        col = DateColumn('date_entered', column_name='Date', model=Person)
        self.assertEqual(col.row_result({'date_entered': datetime.date(2020, 1, 10)}, {}), '10/01/2020')
        self.assertEqual(col.excel('10/01/2020'), datetime.date(2020, 1, 10))
        self.assertEqual(col.excel(''), '')

    def test_date_column_format_hook_overridable(self):
        class UsDate(DateColumn):
            date_str = '%m/%d/%Y'
        col = UsDate('date_entered', column_name='Date', model=Person)
        self.assertEqual(col.row_result({'date_entered': datetime.date(2020, 1, 10)}, {}), '01/10/2020')

    def test_datetime_column_render_and_excel(self):
        col = DateTimeColumn('date_entered', column_name='DT', model=Person)
        dt = datetime.datetime(2020, 1, 10, 14, 30)
        self.assertEqual(col.row_result({'date_entered': dt}, {}), '10/01/2020 14:30')
        self.assertEqual(col.excel('10/01/2020 14:30'), dt)

    def test_tick_column(self):
        col = TickColumn(column_name='active', field='id', model=Person)
        self.assertEqual(col.row_result({'id': 1}, {}), 'true')
        self.assertEqual(col.row_result({'id': 0}, {}), 'false')
        self.assertIn('fa-check-circle', dict(col.options['lookup'])['true'])

    def test_json_boolean_column(self):
        col = LibraryJsonBooleanColumn(column_name='newsletter', json_key='newsletter', field='options', model=Person)
        self.assertEqual(col.row_result({'options': {'newsletter': True}}, {}), 'Yes')
        self.assertEqual(col.row_result({'options': {'newsletter': False}}, {}), 'No')
        self.assertEqual(col.row_result({'options': {}}, {}), 'No')

    def test_locale_currency_column(self):
        col = LocaleCurrencyColumn(column_name='amount', field='amount', model=Payment)
        self.assertEqual(col.row_result({'amount': 12345}, {}), '123.4500')
        render = col.options['render'][0]
        self.assertEqual(render['currency_code'], 'GBP')
        self.assertEqual(render['locale'], 'en_GB')
        self.assertEqual(col.excel('123.45'), 123.45)

    def test_excel_datatable_column_strips_html(self):
        col = ExcelDatatableColumn(column_name='x', field='name', model=Company)
        self.assertEqual(col.excel('<b>Hello</b><br><i>World</i>'), 'Hello, World')
        self.assertEqual(col.excel(None), '')

    def test_column_link_new_tab(self):
        col = ColumnLink(column_name='name', field='name', url_name='column_visibility', new_tab=True, model=Company)
        self.assertIn('target="_blank"', col.options['render'][0]['html'])
        plain = ColumnLink(column_name='name', field='name', url_name='column_visibility', model=Company)
        self.assertNotIn('target="_blank"', plain.options['render'][0]['html'])

    def test_many_to_many_refresh_picks_up_new_related_rows(self):
        col = ManyToManyColumn(column_name='CompanyTags', field='tags__tag', model=Company)
        self.assertNotIn('Green', col.options['lookup_dict'].values())
        green = Tags.objects.create(tag='Green')
        green.company.add(Company.objects.first())
        col.refresh_lookup()
        self.assertIn('Green', col.options['lookup_dict'].values())

    def test_many_to_many_excel(self):
        col = ManyToManyColumn(column_name='CompanyTags', field='tags__tag', model=Company)
        red = Tags.objects.get(tag='Red')
        self.assertEqual(col.excel([red.pk]), 'Red')

    def test_many_to_many_excel_exports_the_blank_text(self):
        # The blank entry only ever reaches options['lookup'], never lookup_dict.
        col = ManyToManyColumn(column_name='CompanyTags', field='tags__tag', model=Company, blank='No tags')
        self.assertEqual(col.excel(col.blank), 'No tags')

    def test_filter_column_titles(self):
        table = make_table()
        f = DatatableFilter('pivot', table, columns=['surname', 'first_name'])
        self.assertEqual([t[1] for t in f.column_titles()], ['surname', 'first_name'])


class TestColumnExcelValues(TestCase):
    """Every column's excel() must turn its own row_result into something Excel can hold -
    no list reprs, no markup, no numbers stranded as text."""

    def setUp(self):
        make_data()

    def test_link_column_exports_display_text_not_the_ref(self):
        col, _ = make_link_table().find_column('person_link')
        self.assertEqual(col.row_result({'id': 7, 'surname': 'Smith'}, {}), [7, 'Smith'])
        self.assertEqual(col.excel([7, 'Smith']), 'Smith')

    def test_link_column_with_a_scalar_field_is_unaffected(self):
        col = ColumnLink(column_name='name', field='name', url_name='column_visibility', model=Company)
        self.assertEqual(col.excel('Acme'), 'Acme')

    def test_choice_column_edit_exports_the_label(self):
        col = ChoiceColumn(column_name='title', field='title', model=Person,
                           choices=[(0, 'Mr'), (1, 'Mrs')], table=make_edit_table())
        self.assertEqual(col.row_result({'title': 0}, {}), [0, 'Mr'])
        self.assertEqual(col.excel([0, 'Mr']), 'Mr')

    def test_editable_fk_column_exports_the_label(self):
        # setup_edit rewrites the field to [id, label], so row_result becomes a pair.
        table = make_edit_table('company__name')
        table.add_columns('company__name')
        col, _ = table.find_column('company__name')
        self.assertEqual(col.edit_type, 'FK')
        self.assertEqual(col.excel([3, 'Acme']), 'Acme')

    def test_currency_column_exports_a_number(self):
        col = CurrencyPenceColumn(column_name='amount', field='amount', model=Payment)
        self.assertEqual(col.excel(col.row_result({'amount': 12345}, {})), 123.45)
        self.assertEqual(col.excel(None), '')

    def test_locale_currency_column_with_a_list_field(self):
        # row_result returns (amount, currency) here; float() used to choke on the pair.
        col = LocaleCurrencyColumn(column_name='amount', field=['amount', 'currency'], model=Payment)
        self.assertEqual(col.excel(col.row_result({'amount': 12345, 'currency': 'USD'}, {})), 123.45)

    def test_text_field_column_exports_newlines_not_br_tags(self):
        col = TextFieldColumn(column_name='notes', field='name', model=Company)
        self.assertEqual(col.row_result({'name': 'one\ntwo'}, {}), 'one<br>two')
        self.assertEqual(col.excel('one<br>two'), 'one\ntwo')
        self.assertEqual(col.excel(None), '')

    def test_button_columns_are_not_exported(self):
        select = SelectColumn(column_name='select', model=Company)
        self.assertTrue(select.xl_dont_show())
        menu = MenuColumn(column_name='menu', field='id', model=Company,
                          menu=HtmlMenu(RequestFactory().get('/'), 'button_group').add_items(
                              ('column_visibility', 'View')))
        self.assertTrue(menu.xl_dont_show())

    def test_ordinary_column_is_exported(self):
        self.assertFalse(DatatableColumn(column_name='name', field='name', model=Company).xl_dont_show())


class TestColumnReference(TestCase):
    """The Column Reference page is hand written, so keep it in step with the package."""

    @staticmethod
    def exported_columns():
        # ColumnNameError / DatatableColumnError are Exceptions and EDIT_CELL_HTML is a str, so the
        # ColumnBase check leaves exactly the column classes.
        return {obj for _, obj in inspect.getmembers(columns_module, inspect.isclass)
                if issubclass(obj, ColumnBase)}

    def test_every_exported_column_is_documented(self):
        missing = self.exported_columns() - set(documented_columns()) - set(ALIAS_COLUMNS)
        self.assertEqual(
            missing, set(),
            f'{sorted(c.__name__ for c in missing)} is exported from django_datatables.columns but is not on '
            f'the Column Reference page. Add a ColumnDoc to the right Section in column_docs.py, or add it to '
            f'ALIAS_COLUMNS if it is an alias of a column that is already documented.')

    def test_modal_columns_are_documented(self):
        # Not exported from django_datatables.columns, so the sweep above cannot police them.
        self.assertLessEqual({'ModalLink', 'ColumnLinkCoalesce'}, {c.__name__ for c in documented_columns()})

    def test_aliases_are_not_also_documented(self):
        both = set(ALIAS_COLUMNS) & set(documented_columns())
        self.assertEqual(both, set(), f'{sorted(c.__name__ for c in both)} is in both ALIAS_COLUMNS and a '
                                      f'Section - it belongs in one or the other.')

    def test_no_column_is_documented_twice(self):
        documented = documented_columns()
        self.assertEqual(len(documented), len(set(documented)), 'a column has two ColumnDoc entries')

    def test_entries_are_columns_with_prose(self):
        for section in COLUMN_SECTIONS:
            for doc in section.columns:
                self.assertTrue(issubclass(doc.column, ColumnBase), f'{doc.name} is not a column class')
                self.assertTrue(doc.summary, f'{doc.name} has no summary')
                self.assertTrue(doc.example, f'{doc.name} has no example')

    def test_demo_links_resolve(self):
        # A renamed url_name should fail here rather than 500 the page.
        for section in COLUMN_SECTIONS:
            for doc in section.columns:
                if doc.demo:
                    reverse(doc.demo)
                    self.assertTrue(doc.demo_title, f'{doc.name} links to {doc.demo} with no title')

    def test_page_renders_every_column(self):
        request = RequestFactory().get('/reference/columns', HTTP_USER_AGENT='test')
        request.user = AnonymousUser()
        response = ColumnReference.as_view()(request)
        self.assertEqual(response.status_code, 200)
        # as_view() returns an unrendered TemplateResponse.
        content = response.render().content.decode()
        for column in documented_columns():
            self.assertIn(column.__name__, content)


class TestMergedColumns(TestCase):
    """Behaviour of the currency / boolean / link column families after de-duplication."""

    def test_currency_columns_share_a_divisor(self):
        pence = CurrencyPenceColumn(column_name='amount', field='amount', model=Payment)
        units = CurrencyColumn(column_name='amount', field='amount', model=Payment)
        self.assertEqual(pence.row_result({'amount': 12345}, {}), '123.45')
        self.assertEqual(units.row_result({'amount': 123.45}, {}), '123.45')
        for col in (pence, units):
            self.assertEqual(col.column_defs['className'], 'dt-right')
            self.assertIsNone(col.row_result({'amount': None}, {}))
            self.assertIsNone(col.row_result({}, {}))

    def test_currency_column_keeps_width_kwarg(self):
        # setup_kwargs used to replace column_defs wholesale, discarding width.
        col = CurrencyPenceColumn(column_name='amount', field='amount', width='80px', model=Payment)
        self.assertEqual(col.column_defs['width'], '80px')
        self.assertEqual(col.column_defs['className'], 'dt-right')

    def test_zero_pence_column_formats_missing_value(self):
        col = ZeroPenceColumn(column_name='amount', field='amount', model=Payment)
        self.assertEqual(col.row_result({'amount': 12345}, {}), '123.45')
        self.assertEqual(col.row_result({'amount': None}, {}), '0.00')

    def test_multi_currency_column_honours_pennies(self):
        # pennies=True means the value is already in whole units, so it must not be divided.
        col = MultiCurrencyColumn(column_name='amount', field=['amount', 'currency'], model=Payment)
        self.assertEqual(col.row_result({'amount': 12345, 'currency': 'USD'}, {}), (123.45, 'USD'))
        whole = MultiCurrencyColumn(column_name='amount', field=['amount', 'currency'], pennies=True, model=Payment)
        self.assertEqual(whole.row_result({'amount': 123, 'currency': 'USD'}, {}), (123, 'USD'))

    def test_multi_currency_column_render_matches_locale_column(self):
        col = MultiCurrencyColumn(column_name='amount', field=['amount', 'currency'], model=Payment)
        render = col.options['render'][0]
        self.assertTrue(render['multi_currency'])
        self.assertEqual(render['function'], 'currency')
        self.assertEqual(render['currency_code'], 'GBP')
        self.assertEqual(render['locale'], 'en_GB')
        self.assertNotIn('multi_currency', LocaleCurrencyColumn(column_name='amount', field='amount',
                                                                model=Payment).options['render'][0])

    def test_month_and_year_month_columns_agree(self):
        month = MonthColumn(column_name='m', field='date_entered', model=Person)
        year_month = YearMonthColumn(column_name='ym', field='date_entered', model=Person)
        data = {'date_entered': datetime.date(2020, 1, 10)}
        self.assertEqual(month.row_result(data, {}), '2020 01')
        self.assertEqual(year_month.row_result(data, {}), month.row_result(data, {}))
        self.assertTrue(year_month.options['hidden'])
        self.assertNotIn('hidden', month.options)
        self.assertEqual(year_month.row_result({'date_entered': None}, {}), '')

    def test_column_link_align_kwarg(self):
        plain = ColumnLink(column_name='name', field='name', url_name='column_visibility', model=Company)
        self.assertNotIn('className', plain.column_defs)
        aligned = ColumnLink(column_name='name', field='name', url_name='column_visibility', align='center',
                             model=Company)
        self.assertEqual(aligned.column_defs['className'], 'dt-center')

    def test_align_column_link_and_view_link_defaults(self):
        centre = AlignColumnLink(column_name='name', field='name', url_name='column_visibility', model=Company)
        self.assertEqual(centre.column_defs['className'], 'dt-center')
        view = ViewLink(column_name='name', url_name='column_visibility', model=Company)
        self.assertEqual(view.column_defs['className'], 'dt-right')
        self.assertIn('View', view.options['render'][0]['html'])
        # An explicit align= still wins over the class default.
        left = ViewLink(column_name='name', url_name='column_visibility', align='left', model=Company)
        self.assertEqual(left.column_defs['className'], 'dt-left')

    def test_view_link_has_no_dead_css_class_kwarg(self):
        view = ViewLink(column_name='name', url_name='column_visibility', model=Company)
        self.assertNotIn('css_class', view.options)

    def test_tick_column_replace_overridable(self):
        col = TickColumn(column_name='active', field='id', replace=('Y', 'N'), model=Person)
        self.assertEqual(dict(col.options['lookup'])['true'], 'Y')

    def test_json_boolean_column_custom_choices(self):
        col = LibraryJsonBooleanColumn(column_name='newsletter', json_key='newsletter', field='options',
                                       choices=['On', 'Off'], model=Person)
        self.assertEqual(col.row_result({'options': {'newsletter': True}}, {}), 'On')
        self.assertEqual(col.row_result({'options': {}}, {}), 'Off')
        self.assertEqual(col.column_defs['width'], '60px')
        self.assertTrue(col.options['no_col_search'])

    def test_multi_menu_column_base_is_a_no_heading_column(self):
        col = MultiMenuColumnBase(column_name='menu', field='id', model=Person)
        self.assertEqual(col.title, '')
        self.assertEqual(col.column_defs['width'], '120px')
        self.assertFalse(col.column_defs['orderable'])
        self.assertTrue(col.options['no_col_search'])
        self.assertEqual(col.options['lookup'], [])

    def test_multi_menu_column_base_requires_a_view_for_menus(self):
        col = MultiMenuColumnBase(column_name='menu', field='id', model=Person)
        with self.assertRaises(DatatableColumnError):
            col.add_menu(1, ('column_visibility', 'View'))

    def test_json_boolean_column_handles_null_json_field(self):
        col = LibraryJsonBooleanColumn(column_name='newsletter', json_key='newsletter', field='options', model=Person)
        self.assertEqual(col.row_result({'options': None}, {}), 'No')

    def test_demo_json_boolean_column_is_the_library_one(self):
        # The demo used to carry its own near-identical copy.
        self.assertIs(JsonBooleanColumn, LibraryJsonBooleanColumn)

    def test_select_column_title_overridable(self):
        self.assertIn('Select all', SelectColumn(column_name='sel', model=Person).title)
        self.assertEqual(SelectColumn(column_name='sel', title='', model=Person).title, '')


class TestManyToManyThroughModelPath(TestCase):
    """A ManyToManyColumn reached through a relation ('company__reverse_tag' on a Person table) takes
    the relation as its model_path, and must key its rows on the related object's pk."""

    def setUp(self):
        make_data()
        self.table = DatatableTable('people', model=Person)
        self.table.add_columns('id', 'first_name', 'company__reverse_tag')

    def test_field_prefixed_once(self):
        self.assertEqual(self.table.columns[2].field, 'company__pk')

    def test_rows_show_the_related_objects_tags(self):
        rows = self.table.get_table_array(RequestFactory().get('/'), self.table.get_query())
        tags = {row[1]: sorted(Tags.objects.get(pk=pk).tag for pk in row[2]) for row in rows}
        self.assertEqual(tags, {'Alice': ['Blue', 'Red'], 'Bob': ['Blue', 'Red'], 'Carol': ['Red'], 'Dave': []})


class TestModelOrdering(TestCase):
    """A table with no sort of its own keeps the model's Meta.ordering rather than clearing it."""

    def setUp(self):
        make_data()

    def test_meta_ordering_used_when_table_sets_no_sort(self):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        with mock.patch.object(Person._meta, 'ordering', ['-first_name']):
            self.assertEqual([r['first_name'] for r in table.get_query()], ['Dave', 'Carol', 'Bob', 'Alice'])

    def test_explicit_order_by_wins(self):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        table.order_by = ['first_name']
        with mock.patch.object(Person._meta, 'ordering', ['-first_name']):
            self.assertEqual([r['first_name'] for r in table.get_query()], ['Alice', 'Bob', 'Carol', 'Dave'])

    def test_distinct_clears_ordering(self):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        table.distinct = []
        with mock.patch.object(Person._meta, 'ordering', ['-surname']):
            self.assertFalse(table.get_query().query.order_by)

    def test_distinct_on_the_base_queryset_clears_ordering_too(self):
        Company.objects.create(name='Twin', order=1)
        Company.objects.create(name='Twin', order=2)

        class DistinctBase(DatatableTable):
            def base_queryset(self):
                return Company.objects.distinct()

        table = DistinctBase('companies', model=Company)
        table.add_columns('name')
        with mock.patch.object(Company._meta, 'ordering', ['order']):
            self.assertEqual([r['name'] for r in table.get_query()].count('Twin'), 1)

    def test_meta_ordering_does_not_split_grouped_rows(self):
        # Django ignores Meta.ordering on GROUP BY queries, so it cannot regroup an aggregate.
        Company.objects.create(name='Duplicate', order=1)
        Company.objects.create(name='Duplicate', order=2)
        table = DatatableTable('companies', model=Company)
        table.add_columns('name', 'people')
        table.initial_values = ['name']
        with mock.patch.object(Company._meta, 'ordering', ['order']):
            self.assertEqual([r['name'] for r in table.get_query()].count('Duplicate'), 1)



class TestRefreshRows(TestCase):

    def setUp(self):
        make_data()
        self.request = RequestFactory().get('/')

    def table(self):
        table = DatatableTable('people', model=Person)
        table.add_columns('id', 'first_name')
        return table

    def row_no(self, first_name):
        return f'i{Person.objects.get(first_name=first_name).pk}'

    def test_each_row_comes_back_keyed_as_the_page_keys_it(self):
        command = self.table().refresh_rows_command(self.request, [self.row_no('Alice'), self.row_no('Carol')])
        self.assertEqual(command['function'], 'refresh_rows')
        self.assertEqual(command['table_id'], 'people')
        self.assertEqual({row_no: row[1] for row_no, row in command['rows'].items()},
                         {self.row_no('Alice'): 'Alice', self.row_no('Carol'): 'Carol'})

    def test_the_tables_own_filter_still_applies_dict_or_q(self):
        for table_filter in ({'first_name__in': ['Alice', 'Bob']}, Q(first_name='Alice') | Q(first_name='Bob')):
            with self.subTest(table_filter=table_filter):
                table = self.table()
                table.filter = table_filter
                command = table.refresh_rows_command(self.request, [self.row_no('Alice'), self.row_no('Carol')])
                self.assertEqual(list(command['rows']), [self.row_no('Alice')])

    def test_a_filter_on_the_id_is_not_replaced(self):
        table = self.table()
        table.filter = {'id__in': [Person.objects.get(first_name='Alice').pk]}
        command = table.refresh_rows_command(self.request, [self.row_no('Alice'), self.row_no('Bob')])
        self.assertEqual(list(command['rows']), [self.row_no('Alice')])

    def test_a_row_gone_or_a_row_no_that_is_not_one_is_left_out(self):
        command = self.table().refresh_rows_command(self.request, ['i999999', 'i', 'x', 'i\u00b2', None, self.row_no('Bob')])
        self.assertEqual(list(command['rows']), [self.row_no('Bob')])
        self.assertEqual(self.table().refresh_rows_command(self.request, None)['rows'], {})

    def test_a_row_id_without_its_prefix_or_too_large_is_left_out(self):
        pk = Person.objects.get(first_name='Alice').pk
        command = self.table().refresh_rows_command(self.request, [f'x{pk}', 'i99999999999999999999', self.row_no('Bob')])
        self.assertEqual(list(command['rows']), [self.row_no('Bob')])

    def test_a_row_id_too_long_to_read_is_left_out(self):
        command = self.table().refresh_rows_command(self.request, ['i' + '9' * 5000, self.row_no('Bob')])
        self.assertEqual(list(command['rows']), [self.row_no('Bob')])

    def test_many_ids_are_read_in_batches(self):
        table = self.table()
        table.REFRESH_BATCH_SIZE = 2
        row_nos = [self.row_no(name) for name in ('Alice', 'Bob', 'Carol', 'Dave')]
        command = table.refresh_rows_command(self.request, row_nos + row_nos)
        self.assertEqual(sorted(command['rows']), sorted(row_nos))

    def test_max_records_does_not_drop_rows_asked_for(self):
        table = self.table()
        table.max_records = 1
        command = table.refresh_rows_command(self.request, [self.row_no('Alice'), self.row_no('Bob'), self.row_no('Carol')])
        self.assertEqual(len(command['rows']), 3)
        self.assertEqual(table.max_records, 1)

    def test_the_tables_filter_is_given_back(self):
        table = self.table()
        table.filter = {'first_name__in': ['Alice', 'Bob']}
        table.refresh_rows_command(self.request, [self.row_no('Alice')])
        self.assertEqual(table.filter, {'first_name__in': ['Alice', 'Bob']})
        command = table.refresh_row_command(self.request, self.row_no('Bob'))
        self.assertEqual(command['data'][1], 'Bob')

    def test_a_table_with_no_id_column_answers_no_rows(self):
        table = DatatableTable('names', model=Person)
        table.add_columns('first_name')
        self.assertEqual(table.refresh_rows_command(self.request, [self.row_no('Alice')])['rows'], {})

    def test_the_view_answers_the_refresh_many_row_command(self):
        class PeopleView(AjaxHelpers, DatatableView):
            model = Person

            def setup_peopleview(self, table):
                table.add_columns('id', 'first_name')

        view = PeopleView()
        view.request = self.request
        view.add_tables()
        commands = json.loads(view.row_refresh_many(table_id='peopleview', row_nos=[self.row_no('Dave')]).content)
        self.assertEqual(commands[0]['rows'][self.row_no('Dave')][1], 'Dave')
        self.assertEqual(json.loads(view.row_refresh_many(table_id='nope', row_nos=[self.row_no('Dave')]).content),
                         [{'function': 'null'}])


MARKUP = '<img src=x onerror=alert(1)>'
ESCAPED = '&lt;img src=x onerror=alert(1)&gt;'


class TestPageCell(TestCase):
    """``page_cell``: what one cell becomes on its way to the page while a table escapes its cells."""

    def test_text_is_escaped(self):
        self.assertEqual(ESCAPED, page_cell(MARKUP))
        self.assertEqual('Doors &amp; Frames', page_cell('Doors & Frames'))

    def test_text_that_reads_as_an_entity_is_escaped_once_more(self):
        # A plain string is text: what somebody typed as '&amp;' is shown as '&amp;'.
        self.assertEqual('&amp;amp;', page_cell('&amp;'))

    def test_markup_marked_safe_is_left_as_it_is(self):
        link = format_html('<a href="/x/">{}</a>', MARKUP)
        self.assertIs(link, page_cell(link))

    def test_a_number_a_bool_and_nothing_are_left_as_they_are(self):
        for value in (7, 2.5, True, None, Decimal('1.50')):
            with self.subTest(value=value):
                self.assertEqual(value, page_cell(value))

    def test_each_item_of_a_list_is_escaped(self):
        self.assertEqual([7, ESCAPED], page_cell([7, MARKUP]))
        self.assertEqual([7, ESCAPED], page_cell((7, MARKUP)))


class OwnHandle(OrderedDatatable):
    """A reorder table with a handle of its own, given as a plain string."""

    handle_html = '<i class="own-handle"></i>'


class SafeNameColumn(DatatableColumn):
    """A column building markup round a name, as a column should: format_html escapes the name and marks the rest."""

    def row_result(self, data, _page_data):
        return format_html('<b>{}</b>', data[self.field])


class EscapingTableTestCase(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name=MARKUP)
        self.request = RequestFactory().get('/')
        self.request.user = AnonymousUser()

    def table(self, *columns, table_class=DatatableTable):
        table = table_class('escaping', model=Company)
        table.add_columns('id', *(columns or ('name',)))
        table.filter = {'pk': self.company.pk}
        return table

    @staticmethod
    def row_cells(table, row):
        return dict(zip(table.all_names(), row))


@override_settings(DATATABLES_ESCAPE_CELLS=True)
class TestEveryWriterEscapesForThePage(EscapingTableTestCase):
    """With the setting on, each place a table writes rows for the page hands it the text escaped."""

    def test_the_ajax_rows(self):
        table = self.table()
        (row,) = json.loads(table.get_json(self.request, table.get_query()))['data']
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])

    def test_rows_written_into_the_page_with_the_table(self):
        table = self.table()
        table.ajax_data = False
        (row,) = json.loads(table.col_def_str())['tableOptions']['data']
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])

    def test_rows_a_view_hands_the_table_itself(self):
        table = DatatableTable('escaping')
        table.add_columns('.id', 'name')
        table.table_data = [{'id': 1, 'name': MARKUP}]
        (row,) = json.loads(table.col_def_str())['tableOptions']['data']
        self.assertEqual([1, ESCAPED], row)

    def test_a_row_redrawn_after_an_edit(self):
        table = self.table()
        command = table.refresh_row_command(self.request, f'i{self.company.pk}')
        self.assertEqual(ESCAPED, self.row_cells(table, command['data'])['name'])

    def test_rows_redrawn_together_keyed_by_their_id(self):
        table = self.table()
        command = table.refresh_rows_command(self.request, [f'i{self.company.pk}'])
        (key, row), = command['rows'].items()
        self.assertEqual(f'i{self.company.pk}', key)
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])

    def test_a_server_side_page(self):
        table = self.table(table_class=ServerSideTable)
        result = json.loads(table.get_server_side_json(self.request, table.get_query(), QueryDict('draw=1')))
        (row,) = result['data']
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])

    def test_a_record_shown_as_two_columns(self):
        table = HorizontalTable('escaping', model=Company, pk=self.company.pk, request=self.request)
        table.add_columns('id', 'name')
        (row,) = json.loads(table.model_table_setup())['data']
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])

    def test_the_page_is_told_its_cells_are_escaped(self):
        """The page's own scripts read a cell back as text, the in-place editor among them."""
        table = self.table()
        self.assertIs(True, json.loads(table.col_def_str())['escape_cells'])
        table.escape_cells = False
        self.assertIs(False, json.loads(table.col_def_str())['escape_cells'])

    def test_a_link_columns_text_is_escaped_and_its_reference_kept(self):
        table = self.table(ColumnLink(column_name='link', field=['id', 'name'], url_name='column_visibility'))
        (row,) = json.loads(table.get_json(self.request, table.get_query()))['data']
        self.assertEqual([self.company.pk, ESCAPED], self.row_cells(table, row)['link'])


@override_settings(DATATABLES_ESCAPE_CELLS=True)
class TestWhatEscapingLeavesAlone(EscapingTableTestCase):

    def test_markup_marked_safe(self):
        table = self.table(SafeNameColumn(column_name='bold', field='name'))
        (row,) = table.get_page_array(self.request, table.get_query())
        self.assertEqual(f'<b>{ESCAPED}</b>', self.row_cells(table, row)['bold'])

    def test_a_column_that_opts_out(self):
        class KeyColumn(DatatableColumn):
            page_escape = False

        for column in (KeyColumn(column_name='key', field='name'),
                       DatatableColumn(column_name='key', field='name', page_escape=False)):
            with self.subTest(column=type(column).__name__):
                table = self.table(column)
                (row,) = table.get_page_array(self.request, table.get_query())
                self.assertEqual(MARKUP, self.row_cells(table, row)['key'])

    def test_what_is_not_a_page(self):
        """get_table_array feeds downloads, the clipboard and spreadsheets, which want the text as it was typed."""
        table = self.table()
        (row,) = table.get_table_array(self.request, table.get_query())
        self.assertEqual(MARKUP, self.row_cells(table, row)['name'])
        (row,) = json.loads(table.table_json_data())
        self.assertEqual(MARKUP, self.row_cells(table, row)['name'])

    def test_a_table_can_turn_it_off_for_itself(self):
        table = self.table()
        table.escape_cells = False
        (row,) = table.get_page_array(self.request, table.get_query())
        self.assertEqual(MARKUP, self.row_cells(table, row)['name'])

    def test_the_reorder_handle(self):
        table = OrderedDatatable('ordered', model=Company, order_field='order')
        table.add_columns('name')
        rows = [self.row_cells(table, row) for row in table.get_page_array(self.request, table.get_query())]
        self.assertIn('<i class="btn btn-sm btn-outline-secondary fas fa-arrows-alt-v"></i>', rows[0].values())
        self.assertEqual([ESCAPED], [row['name'] for row in rows])

    def test_a_subclass_handle_stays_markup(self):
        """A subclass's own handle_html, given as a plain string, is marked safe where the rows use it."""
        table = OwnHandle('ordered', model=Company, order_field='order')
        table.add_columns('name')
        rows = [self.row_cells(table, row) for row in table.get_page_array(self.request, table.get_query())]
        self.assertIn('<i class="own-handle"></i>', rows[0].values())

    def test_the_column_visibility_modals_handle_checkbox_and_titles(self):
        """A title is written into the table's header as html -- SelectColumn's is two buttons -- so the modal
        lists it the same way."""
        table = self.table(SelectColumn(column_name='pick'))
        form = ColumnForm.create_from_table(table, has_default=False)
        rows = [self.row_cells(form.table, row)
                for row in form.table.get_page_array(self.request, form.table.table_data)]
        self.assertTrue(rows)
        for row in rows:
            self.assertIn('<i class="btn', row['handle'])
            self.assertIn('<input', row['enable'])
        (pick,) = [row for row in rows if row['col'] == 'pick']
        self.assertIn('<div class="d-flex"', pick['column'])


class TestOffByDefault(EscapingTableTestCase):
    """Without the setting the page gets what the columns read, as it always has."""

    def test_the_page_gets_the_cell_as_read(self):
        table = self.table()
        (row,) = json.loads(table.get_json(self.request, table.get_query()))['data']
        self.assertEqual(MARKUP, self.row_cells(table, row)['name'])

    def test_a_table_can_turn_it_on_for_itself(self):
        table = self.table()
        table.escape_cells = True
        (row,) = json.loads(table.get_json(self.request, table.get_query()))['data']
        self.assertEqual(ESCAPED, self.row_cells(table, row)['name'])


class TestTextFieldColumnEscaping(TestCase):
    """TextFieldColumn turns newlines into <br>. Escaping the cell afterwards would print the <br>, so on its way to
    the page the column escapes the text and puts the line breaks back. What it reads for anything else -- a
    download, the clipboard, a spreadsheet -- is as it was."""

    TYPED = f'Line one & {MARKUP}\nLine two'

    def rows(self):
        table = DatatableTable('notes')
        table.add_columns(TextFieldColumn(column_name='notes', field='notes'))
        table.table_data = [{'notes': self.TYPED}]
        (column,) = table.columns
        (cell,), = table.get_table_array(None, table.table_data)
        (page_cell_value,), = table.get_page_array(None, table.table_data)
        return column, cell, page_cell_value

    @override_settings(DATATABLES_ESCAPE_CELLS=True)
    def test_escaping_keeps_the_line_breaks(self):
        column, cell, page = self.rows()
        self.assertEqual(f'Line one &amp; {ESCAPED}<br>Line two', page)
        self.assertEqual(f'Line one & {MARKUP}<br>Line two', cell)
        self.assertEqual(self.TYPED, column.excel(cell))

    @override_settings(DATATABLES_ESCAPE_CELLS=True)
    def test_a_spreadsheet_gets_the_text_as_it_was(self):
        table = DatatableTable('notes', model=Company)
        table.add_columns('id', TextFieldColumn(column_name='notes', field='name'))
        Company.objects.create(name='Doors & Frames')
        (row,) = json.loads(table.table_json_data())
        self.assertEqual('Doors & Frames', row[1])

    def test_without_escaping_it_is_as_it_was(self):
        column, cell, page = self.rows()
        self.assertEqual(f'Line one & {MARKUP}<br>Line two', page)
        self.assertEqual(self.TYPED, column.excel(cell))


@override_settings(DATATABLES_ESCAPE_CELLS=True)
class TestARowEditSavesWhatWasTyped(EscapingTableTestCase):
    """The server half of an in-place edit: what the input posts is saved as it is, and the row redrawn after it
    reaches the page escaped once. (The page fills the input with the text an escaped cell stands for -- cell_text in
    filtered-datatable.js -- so it posts the text, not its entities.)"""

    def test_the_saved_value_is_what_was_posted(self):
        typed = "O'Brien & Co <b>"
        table = DatatableTable('editing', model=Company)
        table.edit_fields = ['name']
        table.add_columns('id', 'name')
        column, _ = table.find_column('name')

        column.alter_object(self.company, typed)
        command = table.refresh_row_command(self.request, f'i{self.company.pk}')

        self.company.refresh_from_db()
        self.assertEqual(typed, self.company.name)
        self.assertEqual('O&#x27;Brien &amp; Co &lt;b&gt;', self.row_cells(table, command['data'])['name'])


class LookupTestCase(EscapingTableTestCase):
    def lookup(self, table, column_name):
        """The lookup the page is handed for a column, as a list of [key, label, ...] pairs."""
        options = json.loads(table.col_def_str())['colOptions']
        return options[table.all_names().index(column_name)]['lookup']

    @staticmethod
    def keyed_by_name(**kwargs):
        """A column whose cell is the company's name, and whose lookup is keyed by the name as stored."""
        return DatatableColumn(column_name='stage', field='name',
                               render=[{'function': 'ReplaceLookup', 'html': '<b>%1%</b>', 'var': '%1%'}],
                               lookup=[(MARKUP, 'Painting')], **kwargs)


@override_settings(DATATABLES_ESCAPE_CELLS=True)
class TestALookupGoesWithItsCells(LookupTestCase):
    """A lookup's labels are written into markup by the page's ReplaceLookup, so they are escaped with the cells;
    its keys are matched against the cells, so they are escaped as the cells are."""

    def test_a_many_to_many_columns_names(self):
        tag = Tags.objects.create(tag=MARKUP)
        tag.company.add(self.company)
        table = self.table(ManyToManyColumn(column_name='CompanyTags', field='tags__tag', model=Company, html='%1%'))

        self.assertIn([tag.pk, ESCAPED], self.lookup(table, 'CompanyTags'))
        column, _ = table.find_column('CompanyTags')
        self.assertIn((tag.pk, MARKUP), column.options['lookup'])  # what the server's own filters read

    def test_a_lookup_keyed_by_stored_text_still_finds_its_cell(self):
        table = self.table(self.keyed_by_name())

        (row,) = table.get_page_array(self.request, table.get_query())

        self.assertEqual([[ESCAPED, 'Painting']], self.lookup(table, 'stage'))
        self.assertEqual(ESCAPED, self.row_cells(table, row)['stage'])

    def test_a_label_marked_safe_and_a_tick(self):
        table = self.table(
            TickColumn(column_name='dissolved', field='dissolved'),
            DatatableColumn(column_name='labelled', field='id', lookup=[(1, format_html('{}', 'Doors & Frames'))]),
        )

        self.assertIn('<i class="text-success fas fa-check-circle">', self.lookup(table, 'dissolved')[0][1])
        self.assertEqual([[1, 'Doors &amp; Frames']], self.lookup(table, 'labelled'))

    def test_a_column_that_opts_out_keeps_its_lookup(self):
        table = self.table(self.keyed_by_name(page_escape=False))
        self.assertEqual([[MARKUP, 'Painting']], self.lookup(table, 'stage'))


class TestALookupWithoutEscaping(LookupTestCase):
    def test_the_page_gets_the_lookup_as_it_was(self):
        table = self.table(self.keyed_by_name())
        self.assertEqual([[MARKUP, 'Painting']], self.lookup(table, 'stage'))
