"""A row edit saves an edited cell: the table, the column's index and the row's id all arrive from the page.

Only a column the table made editable (``edit_fields``) is saved, and only on a row the table's query gives - its
filters and the view's ``view_filter``. Every column has ``alter_object``, so without the checks any column of any row
of the table's model could be written.
"""

import django
import pytest
from django.conf import settings

if not settings.configured:
    settings.configure(
        INSTALLED_APPS=['django.contrib.contenttypes', 'django.contrib.auth', 'django_datatables'],
        DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
        USE_TZ=True,
    )
    django.setup()

import json  # noqa: E402

from ajax_helpers.mixins import AjaxHelpers  # noqa: E402
from django.contrib.auth.models import AnonymousUser, User  # noqa: E402
from django.core.exceptions import PermissionDenied  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, models  # noqa: E402
from django.db.models import Count, Q  # noqa: E402
from django.http import Http404  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from django_datatables.columns import ColumnBase  # noqa: E402
from django_datatables.datatables import DatatableView  # noqa: E402

FIRST_NAME, LAST_NAME = 1, 2


class EditablePeople(AjaxHelpers, DatatableView):
    """First names edited in place, for the staff only, less one the view leaves out."""

    model = User
    ajax_commands = ['row']

    @staticmethod
    def setup_table(table):
        table.edit_fields = ['first_name']
        table.filter = {'is_staff': True}
        table.add_columns('id', 'first_name', 'last_name')

    def view_filter(self, query, table):
        return query.exclude(username='left-out-by-the-view')


@pytest.fixture
def people():
    call_command('migrate', verbosity=0)
    User.objects.all().delete()
    return {
        'shown': User.objects.create(username='shown', first_name='Ann', last_name='Shown', is_staff=True),
        'filtered': User.objects.create(username='filtered', first_name='Bob', last_name='Other'),
        'view_filtered': User.objects.create(
            username='left-out-by-the-view', first_name='Cy', last_name='Shown', is_staff=True
        ),
    }


@pytest.fixture
def view():
    page = EditablePeople()
    page.request = RequestFactory().post('/')
    page.request.user = AnonymousUser()
    page.add_tables()
    return page


def edit(view, person, column, value, table_id='editablepeople'):
    row = [person.pk, person.first_name, person.last_name]
    row[column] = value
    return view.row_edit(table_id=table_id, row_no=f'i{person.pk}', changed=[column], row_data=json.dumps(row))


def fresh(person):
    return User.objects.values_list('first_name', 'last_name').get(pk=person.pk)


def test_an_editable_column_on_a_row_the_table_shows_is_saved(people, view):
    response = edit(view, people['shown'], FIRST_NAME, 'Anne')

    assert response.status_code == 200
    assert json.loads(response.content)[0]['function'] == 'refresh_row'
    assert fresh(people['shown']) == ('Anne', 'Shown')


def test_a_column_the_table_did_not_make_editable_is_refused(people, view):
    with pytest.raises(PermissionDenied):
        edit(view, people['shown'], LAST_NAME, 'Changed')

    assert fresh(people['shown']) == ('Ann', 'Shown')


@pytest.mark.parametrize('index', [-1, 3, 'first_name', None])
def test_an_index_that_is_not_a_column_is_refused(people, view, index):
    with pytest.raises(PermissionDenied):
        view.row_edit(table_id='editablepeople', row_no=f'i{people["shown"].pk}', changed=[index], row_data='[]')


def test_a_row_the_tables_filter_leaves_out_is_not_found(people, view):
    with pytest.raises(Http404):
        edit(view, people['filtered'], FIRST_NAME, 'Changed')

    assert fresh(people['filtered']) == ('Bob', 'Other')


def test_a_row_the_views_filter_leaves_out_is_not_found(people, view):
    with pytest.raises(Http404):
        edit(view, people['view_filtered'], FIRST_NAME, 'Changed')

    assert fresh(people['view_filtered']) == ('Cy', 'Shown')


@pytest.mark.parametrize('row_no', ['7', 'i', 'i-1', 'ix', None])
def test_a_row_id_that_is_not_one_is_not_found(people, view, row_no):
    with pytest.raises(Http404):
        view.row_edit(table_id='editablepeople', row_no=row_no, changed=[FIRST_NAME], row_data='[]')


def test_an_unknown_table_is_not_found(people, view):
    with pytest.raises(Http404):
        edit(view, people['shown'], FIRST_NAME, 'Changed', table_id='another')

    assert fresh(people['shown']) == ('Ann', 'Shown')


def page(view_class):
    built = view_class()
    built.request = RequestFactory().post('/')
    built.request.user = AnonymousUser()
    built.add_tables()
    return built


def reply(response):
    return json.loads(response.content)[0]


class HookedPeople(EditablePeople):
    """Set up by its own ``setup_<table_id>`` hook rather than ``setup_table``."""

    @staticmethod
    def setup_table(table):
        pass

    def setup_hookedpeople(self, table):
        EditablePeople.setup_table(table)


def test_a_table_set_up_by_its_own_hook_is_edited(people):
    response = edit(page(HookedPeople), people['shown'], FIRST_NAME, 'Anne', table_id='hookedpeople')

    assert reply(response)['data'][:2] == [people['shown'].pk, 'Anne']
    assert fresh(people['shown']) == ('Anne', 'Shown')


class QFilteredPeople(EditablePeople):
    @staticmethod
    def setup_table(table):
        EditablePeople.setup_table(table)
        table.filter = Q(is_staff=True)


def test_a_table_with_a_q_filter_saves_and_answers_with_the_row(people):
    response = edit(page(QFilteredPeople), people['shown'], FIRST_NAME, 'Anne', table_id='qfilteredpeople')

    assert reply(response)['function'] == 'refresh_row'
    assert fresh(people['shown']) == ('Anne', 'Shown')


class SharedFilterPeople(EditablePeople):
    """Hands every table the same filter dict, as a class attribute."""

    shared_filter = {'is_staff': True}

    def setup_table(self, table):
        EditablePeople.setup_table(table)
        table.filter = self.shared_filter


def test_the_tables_filter_keeps_no_row_id_after_an_edit(people):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)

    edit(page(SharedFilterPeople), people['shown'], FIRST_NAME, 'Anne', table_id='sharedfilterpeople')
    edit(page(SharedFilterPeople), other, FIRST_NAME, 'Dee', table_id='sharedfilterpeople')

    assert SharedFilterPeople.shared_filter == {'is_staff': True}
    assert fresh(people['shown']) == ('Anne', 'Shown')
    assert fresh(other) == ('Dee', 'Shown')


class APeople(EditablePeople):
    @staticmethod
    def setup_table(table):
        EditablePeople.setup_table(table)
        table.filter = {'is_staff': True, 'first_name__startswith': 'A'}


def test_an_edit_that_takes_the_row_out_of_the_table_answers_null(people):
    response = edit(page(APeople), people['shown'], FIRST_NAME, 'Zed', table_id='apeople')

    assert reply(response)['function'] == 'null'
    assert fresh(people['shown']) == ('Zed', 'Shown')


class NarrowedPeople(EditablePeople):
    """Narrows its rows in ``get_table_query``, which the page's rows come from."""

    def get_table_query(self, table, **kwargs):
        return table.get_query(**kwargs).exclude(first_name='Ann')


def test_a_row_the_views_table_query_leaves_out_is_not_found(people):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)

    with pytest.raises(Http404):
        edit(page(NarrowedPeople), people['shown'], FIRST_NAME, 'Changed', table_id='narrowedpeople')
    edit(page(NarrowedPeople), other, FIRST_NAME, 'Dee', table_id='narrowedpeople')

    assert fresh(people['shown']) == ('Ann', 'Shown')
    assert fresh(other) == ('Dee', 'Shown')


class ListedPeople(EditablePeople):
    """Hands the page its rows as a list."""

    def get_table_query(self, table, **kwargs):
        return list(table.get_query(**kwargs))


def test_rows_a_view_hands_over_as_a_list_are_searched_by_id(people):
    edit(page(ListedPeople), people['shown'], FIRST_NAME, 'Anne', table_id='listedpeople')
    with pytest.raises(Http404):
        edit(page(ListedPeople), people['filtered'], FIRST_NAME, 'Changed', table_id='listedpeople')

    assert fresh(people['shown']) == ('Anne', 'Shown')
    assert fresh(people['filtered']) == ('Bob', 'Other')


class CountedPeople(EditablePeople):
    """A table whose rows collapse into an aggregate."""

    @staticmethod
    def setup_table(table):
        EditablePeople.setup_table(table)
        table.add_columns(ColumnBase(column_name='people', field='people_n', calculated=True,
                                     aggregations={'people_n': Count('id')}))


def test_a_table_whose_rows_are_aggregated_holds_no_row_to_edit(people):
    with pytest.raises(Http404):
        edit(page(CountedPeople), people['shown'], FIRST_NAME, 'Changed', table_id='countedpeople')

    assert fresh(people['shown']) == ('Ann', 'Shown')


@pytest.mark.parametrize('table_id', [['editablepeople'], {'id': 1}, 7])
def test_a_table_id_that_is_not_a_string_is_not_found(people, view, table_id):
    with pytest.raises(Http404):
        edit(view, people['shown'], FIRST_NAME, 'Changed', table_id=table_id)

    assert fresh(people['shown']) == ('Ann', 'Shown')


def test_a_refresh_answers_null_for_a_row_the_views_filter_leaves_out(people, view):
    response = view.row_refresh(table_id='editablepeople', row_no=f'i{people["view_filtered"].pk}')

    assert reply(response)['function'] == 'null'


def test_a_refresh_answers_null_for_a_row_the_tables_filter_leaves_out(people, view):
    response = view.row_refresh(row_no=f'i{people["filtered"].pk}')

    assert reply(response)['function'] == 'null'


def test_a_refresh_sends_a_row_the_table_shows(people):
    response = page(HookedPeople).row_refresh(row_no=f'i{people["shown"].pk}')

    assert reply(response)['function'] == 'refresh_row'
    assert reply(response)['data'][:3] == [people['shown'].pk, 'Ann', 'Shown']


@pytest.mark.parametrize('row_no', ['7', 'i-1', None])
def test_a_refresh_answers_null_for_a_row_id_that_is_not_one(people, view, row_no):
    assert reply(view.row_refresh(row_no=row_no))['function'] == 'null'


@pytest.mark.parametrize('table_id', ['another', ['editablepeople']])
def test_a_refresh_answers_null_for_a_table_the_view_does_not_have(people, view, table_id):
    assert reply(view.row_refresh(table_id=table_id, row_no=f'i{people["shown"].pk}'))['function'] == 'null'


class SlicedPeople(EditablePeople):
    def get_table_query(self, table, **kwargs):
        return table.get_query(**kwargs).order_by('id')[:1]


class CombinedPeople(EditablePeople):
    def get_table_query(self, table, **kwargs):
        query = table.get_query(**kwargs).order_by()
        return query.union(query)


@pytest.mark.parametrize('view_class', [SlicedPeople, CombinedPeople])
def test_rows_a_view_hands_over_sliced_or_combined_are_searched_by_id(people, view_class):
    response = edit(page(view_class), people['shown'], FIRST_NAME, 'Anne', table_id=view_class.__name__.lower())

    assert reply(response)['function'] == 'refresh_row'
    assert fresh(people['shown']) == ('Anne', 'Shown')


def test_a_row_past_the_slice_a_view_hands_over_is_not_found(people):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)

    with pytest.raises(Http404):
        edit(page(SlicedPeople), other, FIRST_NAME, 'Changed', table_id='slicedpeople')

    assert fresh(other) == ('Di', 'Shown')


def test_a_refresh_answers_null_for_a_row_the_views_table_query_leaves_out(people):
    response = page(NarrowedPeople).row_refresh(row_no=f'i{people["shown"].pk}')

    assert reply(response)['function'] == 'null'


def test_a_refresh_of_many_rows_sends_only_rows_the_table_shows(people):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)
    row_nos = [f'i{people["shown"].pk}', f'i{other.pk}', f'i{people["filtered"].pk}',
               f'i{people["view_filtered"].pk}', 'x1', 7]

    command = reply(page(NarrowedPeople).row_refresh_many(row_nos=row_nos))

    assert command['function'] == 'refresh_rows'
    assert list(command['rows']) == [f'i{other.pk}']


@pytest.mark.parametrize('row_nos', [None, 'i1', {'i1': 1}])
def test_a_refresh_of_many_rows_with_no_list_sends_none(people, view, row_nos):
    assert reply(view.row_refresh_many(row_nos=row_nos))['rows'] == {}


def test_the_only_row_commands_are_the_row_handlers():
    """AjaxHelpers answers ``{row: '<name>'}`` with the view's ``row_<name>``, so no helper takes the prefix."""
    assert {name for name in dir(DatatableView) if name.startswith('row_')} == {
        'row_edit', 'row_refresh', 'row_refresh_many', 'row_column'}


def most_parameters(call):
    """What ``call`` returns, and the most parameters any one statement it made sent to the database."""
    sizes = [0]

    def record(execute, sql, params, many, context):
        sizes.append(len(params or ()))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(record):
        result = call()
    return result, max(sizes)


def test_a_refresh_of_rows_a_view_hands_over_as_a_list_sends_only_the_posted_keys(people):
    """The posted ids are searched in the list here, so the list's other rows' keys never go to the database: a long
    list ran past the database's limit on parameters (SQLite's is 32,766)."""
    User.objects.bulk_create(User(username=f'many-{n}', is_staff=True) for n in range(300))
    row_nos = [f'i{people["shown"].pk}', f'i{people["filtered"].pk}']

    response, most = most_parameters(lambda: page(ListedPeople).row_refresh_many(row_nos=row_nos))

    assert list(reply(response)['rows']) == [f'i{people["shown"].pk}']
    assert most < 20


class ListedPeopleBarOne(EditablePeople):
    """Hands the page its rows as a list, leaving out one the table's own query gives."""

    def get_table_query(self, table, **kwargs):
        return [row for row in table.get_query(**kwargs) if row['first_name'] != 'Di']


def test_a_refresh_of_many_rows_leaves_out_a_row_only_the_views_list_drops(people):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)
    row_nos = [f'i{people["shown"].pk}', f'i{other.pk}']

    command = reply(page(ListedPeopleBarOne).row_refresh_many(row_nos=row_nos))

    assert list(command['rows']) == [f'i{people["shown"].pk}']


class Code(models.Model):
    """A table whose primary key is text, here holding digits."""

    id = models.CharField(primary_key=True, max_length=10)
    name = models.CharField(max_length=20)

    class Meta:
        app_label = 'django_datatables'


@pytest.fixture
def codes():
    with connection.schema_editor() as editor:
        editor.create_model(Code)
    Code.objects.bulk_create([Code(id='5', name='five'), Code(id='7', name='seven')])
    yield
    with connection.schema_editor() as editor:
        editor.delete_model(Code)


class Codes(AjaxHelpers, DatatableView):
    model = Code
    ajax_commands = ['row']

    @staticmethod
    def setup_table(table):
        table.add_columns('id', 'name')


class ListedCodes(Codes):
    def get_table_query(self, table, **kwargs):
        return list(table.get_query(**kwargs))


@pytest.mark.parametrize('view_class', [Codes, ListedCodes])
def test_rows_whose_key_is_text_holding_digits_are_refreshed(codes, view_class):
    """A row id is read as a number, and the database hands back a text key as text: the two are compared as the key
    field reads them."""
    assert reply(page(view_class).row_refresh(row_no='i5'))['function'] == 'refresh_row'
    assert sorted(reply(page(view_class).row_refresh_many(row_nos=['i5', 'i7', 'i9']))['rows']) == ['i5', 'i7']


class Answering(ColumnBase):
    """A column drawn with an input in each row, whose posts (``django_datatables.b_r``) the view's ``row_column``
    hands to the column's own ``row_column``. It notes each row it is asked about."""

    rows = []

    def row_column(self, **kwargs):
        self.rows.append(kwargs['row_no'])
        return 'null'


ANSWER = 3


class AnsweringPeople(EditablePeople):
    @staticmethod
    def setup_table(table):
        EditablePeople.setup_table(table)
        table.add_columns(Answering(column_name='answer', field='id'))


class NarrowedAnsweringPeople(AnsweringPeople, NarrowedPeople):
    pass


@pytest.fixture
def answered():
    Answering.rows = []
    return Answering.rows


def post_column(view_class, person, table_id=None, column=ANSWER, row_no=...):
    """Post from the input in a row's cell, as ``django_datatables.b_r`` does; by default the person's row."""
    return page(view_class).row_column(
        table_id=view_class.__name__.lower() if table_id is None else table_id, column=column,
        row_no=f'i{person.pk}' if row_no is ... else row_no, row_data='[]', inputs='')


def test_a_column_is_handed_a_post_from_a_row_the_table_shows(people, answered):
    response = post_column(AnsweringPeople, people['shown'])

    assert reply(response)['function'] == 'null'
    assert answered == [f'i{people["shown"].pk}']


@pytest.mark.parametrize('person', ['filtered', 'view_filtered'])
def test_a_column_is_not_handed_a_post_from_a_row_the_tables_filters_leave_out(people, answered, person):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people[person])

    assert answered == []


def test_a_column_is_not_handed_a_post_from_a_row_the_views_table_query_leaves_out(people, answered):
    other = User.objects.create(username='other', first_name='Di', last_name='Shown', is_staff=True)

    with pytest.raises(Http404):
        post_column(NarrowedAnsweringPeople, people['shown'])
    post_column(NarrowedAnsweringPeople, other)

    assert answered == [f'i{other.pk}']


@pytest.mark.parametrize('row_no', ['7', 'i', 'i-1', 'ix', 'i99999', None, ['i1']])
def test_a_column_is_not_handed_a_post_whose_row_id_is_not_a_row_the_table_shows(people, answered, row_no):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], row_no=row_no)

    assert answered == []


@pytest.mark.parametrize('table_id', ['another', ['answeringpeople'], {'id': 1}, 7])
def test_a_column_post_to_a_table_the_view_does_not_have_is_not_found(people, answered, table_id):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], table_id=table_id)

    assert answered == []


@pytest.mark.parametrize('column', [4, -1, 'answer', None])
def test_a_column_post_to_a_column_the_table_does_not_have_is_not_found(people, answered, column):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], column=column)

    assert answered == []
