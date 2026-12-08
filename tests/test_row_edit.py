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
from django.http import Http404  # noqa: E402
from django.test import RequestFactory  # noqa: E402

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
