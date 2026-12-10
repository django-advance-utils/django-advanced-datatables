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
import uuid  # noqa: E402

from ajax_helpers.mixins import AjaxHelpers  # noqa: E402
from django.contrib.auth.models import AnonymousUser, User  # noqa: E402
from django.core.exceptions import PermissionDenied  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, models  # noqa: E402
from django.db.models import Count, Q  # noqa: E402
from django.http import Http404  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils.html import escape  # noqa: E402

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


OMIT = object()


def post_column(view_class, person, **posted):
    """Post from the input in a row's cell, as ``django_datatables.b_r`` does: from the person's row, with the row as
    the page has it. A keyword replaces what is posted under its name, and ``OMIT`` leaves it out."""
    sent = {'table_id': view_class.__name__.lower(), 'column': ANSWER, 'row_no': f'i{person.pk}',
            'row_data': json.dumps([person.pk, person.first_name, person.last_name, '']), 'inputs': '', **posted}
    return page(view_class).row_column(**{name: value for name, value in sent.items() if value is not OMIT})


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


@pytest.mark.parametrize('row_no', ['7', 'i', 'i-1', 'ix', 'i1.5', 'i99999', 'i' + '9' * 30, None, ['i1'], OMIT])
def test_a_column_is_not_handed_a_post_whose_row_id_is_not_a_row_the_table_shows(people, answered, row_no):
    """A table with no id column gives its rows no id, so the page posts none (``OMIT``)."""
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], row_no=row_no)

    assert answered == []


class AnsweringPeopleWithNoIdColumn(EditablePeople):
    """A table with no id column, so its rows have no id for a post to name."""

    @staticmethod
    def setup_table(table):
        table.filter = {'is_staff': True}
        table.add_columns('first_name', 'last_name', Answering(column_name='answer', field='username'))


@pytest.mark.parametrize('row_data', [
    lambda person: json.dumps([person.first_name, person.last_name, '']),
    lambda person: json.dumps([person.pk, person.first_name, person.last_name, '']),
    lambda person: OMIT,
], ids=['its cells', 'an id cell as well', 'none'])
def test_a_post_naming_a_row_of_a_table_with_no_id_column_is_not_found(people, answered, row_data):
    with pytest.raises(Http404):
        post_column(AnsweringPeopleWithNoIdColumn, people['shown'], column=2, row_data=row_data(people['shown']))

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


def test_a_column_post_to_a_column_with_no_row_column_of_its_own_is_not_found(people, answered):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], column=FIRST_NAME)


def test_a_column_is_not_handed_a_post_whose_row_names_another_row(people, answered):
    """The row posted names a row the table leaves out, while ``row_no`` names one it shows."""
    hidden = people['filtered']

    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], row_data=json.dumps([hidden.pk, 'Bob', 'Other', '']))

    assert answered == []


@pytest.mark.parametrize('row_data', [
    lambda pk: '[]', lambda pk: '{}', lambda pk: json.dumps({'0': pk}), lambda pk: 'not json', lambda pk: '"1"',
    lambda pk: '[null]', lambda pk: None, lambda pk: 7,
], ids=['empty list', 'empty object', 'object keyed by the cell', 'not json', 'text', 'null cell', 'none', 'number'])
def test_a_column_is_not_handed_a_post_whose_row_has_no_id_cell(people, answered, row_data):
    with pytest.raises(Http404):
        post_column(AnsweringPeople, people['shown'], row_data=row_data(people['shown'].pk))

    assert answered == []


def test_a_column_is_handed_a_post_that_sends_no_row(people, answered):
    post_column(AnsweringPeople, people['shown'], row_data=OMIT)

    assert answered == [f'i{people["shown"].pk}']


class AnsweringCodes(Codes):
    @staticmethod
    def setup_table(table):
        table.add_columns('id', 'name', Answering(column_name='answer', field='id'))


def post_code_column(code, row_no=None, view_class=AnsweringCodes, page_key=None):
    """Posts from the code's row as the page sends it: page_key is its id cell as the page has it."""
    page_key = code.pk if page_key is None else page_key
    return page(view_class).row_column(table_id=view_class.__name__.lower(), column=2, row_no=row_no or f'i{page_key}',
                                       row_data=json.dumps([page_key, code.name, '']), inputs='')


def test_a_column_is_handed_a_post_from_a_row_whose_key_is_text(codes, answered):
    letters = Code.objects.create(id='AB1', name='letters')

    post_code_column(letters)
    post_code_column(Code.objects.get(pk='5'))
    with pytest.raises(Http404):
        post_code_column(letters, row_no='iAB2')

    assert answered == ['iAB1', 'i5']


class EscapingAnsweringCodes(AnsweringCodes):
    @staticmethod
    def setup_table(table):
        AnsweringCodes.setup_table(table)
        table.escape_cells = True


class EscapingAnsweringPeople(AnsweringPeople):
    @staticmethod
    def setup_table(table):
        AnsweringPeople.setup_table(table)
        table.escape_cells = True


def test_a_column_is_handed_a_post_from_a_row_whose_number_key_the_page_has_not_escaped(people, answered):
    post_column(EscapingAnsweringPeople, people['shown'])

    with pytest.raises(Http404):
        post_column(EscapingAnsweringPeople, people['shown'],
                    row_data=json.dumps([people['filtered'].pk, 'Ann', 'Shown', '']))

    assert answered == [f'i{people["shown"].pk}']


class EscapingAnsweringCodesWithPlainKeys(AnsweringCodes):
    """Escapes its cells for the page, but not its id column's."""

    @staticmethod
    def setup_table(table):
        AnsweringCodes.setup_table(table)
        table.escape_cells = True
        table.columns[0].page_escape = False


QUOTED = 'O\'B & <C>'


def test_a_column_is_handed_a_post_from_a_row_whose_key_the_page_has_escaped(codes, answered):
    quoted = Code.objects.create(id=QUOTED, name='quoted')

    post_code_column(quoted, view_class=EscapingAnsweringCodes, page_key=escape(QUOTED))

    assert answered == [f'i{escape(QUOTED)}']


@pytest.mark.parametrize('key', ['&amp;', '&lt;b&gt;'])
def test_a_key_that_is_entity_text_is_unescaped_once(codes, answered, key):
    """The page escapes it again (``&amp;amp;``), so it is read back as the entity text, not what that text names."""
    entity = Code.objects.create(id=key, name='entity')

    post_code_column(entity, view_class=EscapingAnsweringCodes, page_key=escape(key))

    assert answered == [f'i{escape(key)}']


def test_an_escaped_key_names_another_row_where_the_page_has_it_unescaped(codes, answered):
    quoted = Code.objects.create(id=QUOTED, name='quoted')

    for view_class in AnsweringCodes, EscapingAnsweringCodesWithPlainKeys:
        with pytest.raises(Http404):
            post_code_column(quoted, view_class=view_class, page_key=escape(QUOTED))
        post_code_column(quoted, view_class=view_class)

    assert answered == [f'i{QUOTED}', f'i{QUOTED}']


def test_an_escaped_row_data_id_cell_must_still_name_the_row(codes, answered):
    quoted = Code.objects.create(id=QUOTED, name='quoted')

    with pytest.raises(Http404):
        post_code_column(quoted, view_class=EscapingAnsweringCodes, row_no=f'i{escape(QUOTED)}', page_key=escape('5'))

    assert answered == []


class Ticket(models.Model):
    """A table whose primary key is a UUID."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    name = models.CharField(max_length=20)

    class Meta:
        app_label = 'django_datatables'


@pytest.fixture
def tickets():
    with connection.schema_editor() as editor:
        editor.create_model(Ticket)
    yield [Ticket.objects.create(name='one'), Ticket.objects.create(name='two')]
    with connection.schema_editor() as editor:
        editor.delete_model(Ticket)


class AnsweringTickets(AjaxHelpers, DatatableView):
    model = Ticket
    ajax_commands = ['row']

    @staticmethod
    def setup_table(table):
        table.filter = {'name': 'one'}
        table.add_columns('id', 'name', Answering(column_name='answer', field='id'))


@pytest.mark.parametrize('row_no, found', [
    (lambda shown, hidden: f'i{shown.pk}', True),
    (lambda shown, hidden: f'i{hidden.pk}', False),
    (lambda shown, hidden: f'i{uuid.uuid4()}', False),
    (lambda shown, hidden: 'inot-a-uuid', False),
], ids=['shown', 'filtered out', 'no such row', 'not a uuid'])
def test_a_column_is_handed_a_post_from_a_row_whose_key_is_a_uuid_only_when_the_table_shows_it(
        people, tickets, answered, row_no, found):
    shown, hidden = tickets
    posted = row_no(shown, hidden)

    def post():
        return page(AnsweringTickets).row_column(table_id='answeringtickets', column=2, row_no=posted,
                                                 row_data=json.dumps([posted[1:], 'one', '']), inputs='')

    if found:
        post()
    else:
        with pytest.raises(Http404):
            post()

    assert answered == ([posted] if found else [])


class AnsweringRows(AjaxHelpers, DatatableView):
    """A table with no model, drawn from rows it is handed (``table_data``)."""

    ajax_commands = ['row']

    @staticmethod
    def setup_table(table):
        table.table_data = [{'id': 1, 'name': 'one'}, {'id': 2, 'name': 'two'}]
        table.add_columns('id', 'name', Answering(column_name='answer', field='id'))


@pytest.mark.parametrize('row, found', [(2, True), (3, False)])
def test_a_column_of_a_table_drawn_from_rows_it_is_handed_is_handed_a_post_from_one_of_them(
        people, answered, row, found):
    def post():
        return page(AnsweringRows).row_column(table_id='answeringrows', column=2, row_no=f'i{row}',
                                              row_data=json.dumps([row, 'two', '']), inputs='')

    if found:
        post()
    else:
        with pytest.raises(Http404):
            post()

    assert answered == ([f'i{row}'] if found else [])
