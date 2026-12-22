if (typeof django_datatables === 'undefined') {
    var django_datatables = function () {
        var setup = {};
        var DataTables = {};

        // A sticky thead (sticky_header on a table that does not scroll) is marked dt-sticky-header-stuck while it is
        // held away from where it sits, which is while it overlaps the rows, and its table's borders are collapsed.
        // The page's own borders are left as they are, and a collapsed border is drawn with the table, so the rule
        // under the headings stays behind and scrolls off with the rows; datatables.css draws one on the stuck
        // headings instead. Separated borders are the cells' own and move with them, so they need none. Checked once
        // a frame at most, on any scroll in the page (scroll events do not bubble, so it listens in the capture
        // phase), on a resize and on a draw, which can shorten the table under stuck headings. It stops once the
        // table is destroyed or gone from the page.
        //
        // The rule goes under the cells that reach the thead's last row, marked dt-sticky-header-bottom: that row's
        // own, and any cell above spanning down to it. A cell spanning rows that stops short of the last, as one can
        // in a heading three rows deep, is not marked. The marks are set each time the headings stick, and again on
        // the next check after a draw or a change of the columns shown, which can lay the heading out again.
        function watch_stuck_thead(settings) {
            var table = settings.nTable
            var thead = settings.nTHead
            var tbody = settings.nTBody
            var queued = false
            var remark = true
            var mark_bottom_cells = function () {
                var rows = thead.rows
                for (var r = 0; r < rows.length; r++) {
                    var cells = rows[r].cells
                    for (var c = 0; c < cells.length; c++) {
                        cells[c].classList.toggle('dt-sticky-header-bottom', r + cells[c].rowSpan >= rows.length)
                    }
                }
            }
            var check = function () {
                queued = false
                if (!thead.isConnected) {
                    stop()
                    return
                }
                var stuck = thead.getBoundingClientRect().bottom > tbody.getBoundingClientRect().top + 0.5 &&
                    getComputedStyle(table).borderCollapse === 'collapse'
                if (stuck && (remark || !thead.classList.contains('dt-sticky-header-stuck'))) {
                    mark_bottom_cells()
                    remark = false
                }
                thead.classList.toggle('dt-sticky-header-stuck', stuck)
            }
            var queue = function () {
                if (!queued) {
                    queued = true
                    requestAnimationFrame(check)
                }
            }
            var relayout = function () {
                remark = true
                queue()
            }
            var stop = function () {
                document.removeEventListener('scroll', queue, true)
                window.removeEventListener('resize', queue)
                $(table).off('draw.dt column-visibility.dt', relayout)
            }
            document.addEventListener('scroll', queue, {capture: true, passive: true})
            window.addEventListener('resize', queue, {passive: true})
            $(table).on('draw.dt column-visibility.dt', relayout)
            $(table).on('destroy.dt', function (e) {
                // A table nested in one of its rows sends its own destroy up through this one.
                if (e.target === table) {
                    stop()
                }
            })
            queue()
        }

        // resizable_columns: a handle on the edge of each column heading, dragged to set the column's width.
        //
        // Until a column is dragged, or a saved width is loaded, the table is laid out exactly as without the option.
        // From then on the table has a fixed layout (dt-columns-resized) and its columns take the widths kept here, by
        // column name. DataTables works out widths of its own and writes them to the columns when the table's space or
        // its shown columns change, so these are written again after each time it does (column-sizing). It measures a
        // copy of the table to do it, so the fixed layout comes off first (column-calc), or it would measure that.
        //
        // A table that scrolls sideways (scrollX) gets wider or narrower as a column does. Any other keeps its width,
        // so what a column gains its neighbour loses, and the last column has no handle. Its widths are written as
        // shares of the table, so they follow the window.
        //
        // The widths are saved in the table's state, with its sort and filters. A double click on any handle drops
        // them all, and the table goes back to DataTables' own.
        function resizable_columns(settings) {
            var MIN_WIDTH = 30
            var table = settings.nTable
            var api = new $.fn.dataTable.Api(settings)
            var columns = settings.aoColumns
            var scrolls = !!settings.oScroll.sX
            var side_tables = [settings.nScrollHead, settings.nScrollFoot].filter(Boolean).map(function (box) {
                return box.querySelector('table')
            }).filter(Boolean)
            var all_tables = [table].concat(side_tables)
            var widths = {}
            var handles = []

            var key = function (index) {
                return columns[index].sName || String(index)
            }
            var visible = function () {
                return columns.map(function (column, index) {
                    return index
                }).filter(function (index) {
                    return columns[index].bVisible
                })
            }
            var resized = function () {
                return Object.keys(widths).length > 0
            }
            var drawn_width = function (index) {
                var cell = api.column(index).header()
                return cell.getBoundingClientRect().width / (cell.colSpan || 1)
            }
            // A column shown since the widths were set has none yet, so it takes the one DataTables gave it.
            var width_of = function (index) {
                if (widths[key(index)]) {
                    return widths[key(index)]
                }
                var own = /^[\d.]+(px)?$/.test(columns[index].sWidth) ? parseFloat(columns[index].sWidth) : 0
                return own || drawn_width(index) || 100
            }
            var set_fixed = function (on) {
                all_tables.forEach(function (t) {
                    t.classList.toggle('dt-columns-resized', on)
                })
                if (!on) {
                    table.style.minWidth = ''
                }
            }
            var apply = function () {
                if (!resized()) {
                    return
                }
                var shown = visible()
                var shown_widths = shown.map(width_of)
                var total = shown_widths.reduce(function (sum, width) {
                    return sum + width
                }, 0)
                shown.forEach(function (index, i) {
                    var width = scrolls ? shown_widths[i] + 'px' : (100 * shown_widths[i] / total) + '%'
                    columns[index].colEl.css({width: width, minWidth: ''})
                })
                set_fixed(true)
                if (scrolls) {
                    table.style.minWidth = total + 'px'
                }
                // The headings and footer of a table that scrolls are tables of their own, kept in step with the rows.
                side_tables.forEach(function (side) {
                    $(side).children('colgroup').remove()
                    $(side).append(settings.colgroup.clone())
                    side.style.width = side.parentNode.style.width = table.offsetWidth + 'px'
                })
            }
            var reset = function () {
                widths = {}
                set_fixed(false)
                columns.forEach(function (column) {
                    column.colEl.css({width: '', minWidth: ''})
                })
                // DataTables measures against the space the table has, which headings still at the old width can hold
                // open where the box round it grows with what is in it.
                side_tables.forEach(function (side) {
                    side.style.width = side.parentNode.style.width = ''
                })
                api.columns.adjust()
                api.state.save()
            }

            var start_drag = function (handle, index, down) {
                var shown = visible()
                var start = {}
                shown.forEach(function (i) {
                    start[i] = drawn_width(i)
                })
                var neighbour = shown[shown.indexOf(index) + 1]
                var total = shown.reduce(function (sum, i) {
                    return sum + start[i]
                }, 0)
                // What a scrolling table can lose before it no longer fills its space.
                var spare = scrolls ? Math.max(0, total - settings.nScrollBody.clientWidth) : 0
                var direction = getComputedStyle(table).direction === 'rtl' ? -1 : 1
                var moved = false
                var frame = null
                var change = 0

                var resize = function () {
                    frame = null
                    var by = Math.max(change, Math.min(0, MIN_WIDTH - start[index]))
                    var from_neighbour = scrolls ? Math.min(0, by + spare) : by
                    if (neighbour === undefined) {
                        by -= from_neighbour
                        from_neighbour = 0
                    } else if (from_neighbour > 0) {
                        by = from_neighbour = Math.min(by, Math.max(0, start[neighbour] - MIN_WIDTH))
                    }
                    shown.forEach(function (i) {
                        widths[key(i)] = start[i]
                    })
                    widths[key(index)] = start[index] + by
                    if (neighbour !== undefined) {
                        widths[key(neighbour)] = start[neighbour] - from_neighbour
                    }
                    apply()
                }
                var move = function (e) {
                    if (e.pointerId !== down.pointerId) {
                        return
                    }
                    change = (e.clientX - down.clientX) * direction
                    // A click, or either half of a double click, may shake a little.
                    if (!moved && Math.abs(change) < 3) {
                        return
                    }
                    moved = true
                    if (frame === null) {
                        frame = requestAnimationFrame(resize)
                    }
                }
                var end = function (e) {
                    if (e.pointerId !== down.pointerId) {
                        return
                    }
                    handle.removeEventListener('pointermove', move)
                    handle.removeEventListener('lostpointercapture', end)
                    handle.classList.remove('dt-column-resizer-active')
                    if (!moved) {
                        return
                    }
                    if (frame !== null) {
                        cancelAnimationFrame(frame)
                        resize()
                    }
                    if (settings.nScrollBody) {
                        // Rows that wrap differently can bring the vertical scrollbar in or out.
                        api.columns.adjust()
                    }
                    api.state.save()
                    // The click that ends a drag can land on the heading rather than the handle, and would sort.
                    var swallow = function (click) {
                        click.stopPropagation()
                        click.preventDefault()
                    }
                    window.addEventListener('click', swallow, true)
                    setTimeout(function () {
                        window.removeEventListener('click', swallow, true)
                    }, 0)
                }
                handle.setPointerCapture(down.pointerId)
                handle.classList.add('dt-column-resizer-active')
                handle.addEventListener('pointermove', move)
                handle.addEventListener('lostpointercapture', end)
            }

            columns.forEach(function (column, index) {
                var cell = api.column(index).header()
                if (!cell || cell.colSpan > 1) {
                    return
                }
                var handle = document.createElement('div')
                handle.className = 'dt-column-resizer'
                handle.setAttribute('aria-hidden', 'true')
                handle.addEventListener('pointerdown', function (e) {
                    if (e.button === 0 && e.isPrimary) {
                        start_drag(handle, index, e)
                    }
                })
                // The heading sorts on a click, and a drag would select the page's text.
                handle.addEventListener('mousedown', function (e) {
                    e.preventDefault()
                    e.stopPropagation()
                })
                handle.addEventListener('click', function (e) {
                    e.stopPropagation()
                })
                handle.addEventListener('dblclick', function (e) {
                    e.stopPropagation()
                    if (resized()) {
                        reset()
                    }
                })
                cell.classList.add('dt-resizable-column')
                cell.appendChild(handle)
                handles.push(handle)
            })
            settings.nTableWrapper.classList.toggle('dt-resizable-scroll', scrolls)

            var saved = settings.oLoadedState && settings.oLoadedState.column_widths
            if (saved && typeof saved === 'object') {
                columns.forEach(function (column, index) {
                    var width = saved[key(index)]
                    if (typeof width === 'number' && isFinite(width) && width > 0) {
                        widths[key(index)] = width
                    }
                })
            }

            // A table nested in a row sends its own events up through this one.
            var own = function (handler) {
                return function (e, e_settings, data) {
                    if (e.target === table) {
                        handler(data)
                    }
                }
            }
            $(table).on('column-calc.dt', own(function () {
                set_fixed(false)
            }))
            $(table).on('column-sizing.dt column-visibility.dt', own(apply))
            $(table).on('stateSaveParams.dt', own(function (data) {
                if (resized()) {
                    data.column_widths = widths
                }
            }))
            $(table).on('destroy.dt', own(function () {
                widths = {}
                set_fixed(false)
                handles.forEach(function (handle) {
                    handle.parentNode.classList.remove('dt-resizable-column')
                    handle.remove()
                })
            }))
        }

        function deselect(table_id, items){
            django_datatables.DataTables[table_id].selected = django_datatables.DataTables[table_id].selected.filter(function(v){
                return items.indexOf(v) == -1;
            })
        }

        function select(table_id, items){
            for (var i =0;i<items.length; i++){
                if (django_datatables.DataTables[table_id].selected.indexOf(items[i]) === -1){
                    django_datatables.DataTables[table_id].selected.push(items[i])
                }
            }
        }

        function select_item(button) {
            var table_id = $(button).closest('table').attr('id');
            var id = parseInt($(button).prop('name'));
            if ($(button).prop('checked')){
                select(table_id, [id])
            } else {
                deselect(table_id, [id])
            }
            django_datatables.DataTables[table_id].proc_filters();
            django_datatables.DataTables[table_id].exec_filter('refresh')
        }

        function column_select(button) {
            var table_id = $(button).closest('table').attr('id');
            if(table_id === undefined) {
                var table = $(button).closest('table').closest('.dt-container').find('.dt-scroll-body table.display');
                table_id = table.attr('id');
            }

            var set_checked = $(button).attr('data-command') !== 'clear';
            if (set_checked){
                select(table_id, django_datatables.DataTables[table_id].table.api().column(0, {"filter": "applied"}).data())
            } else {
                deselect(table_id, django_datatables.DataTables[table_id].table.api().column(0, {"filter": "applied"}).data())
            }
            django_datatables.DataTables[table_id].table.api().column(0, {"filter": "applied"}).nodes().to$().each(function () {
                $("input", this).prop('checked', set_checked);
            });
            django_datatables.DataTables[table_id].proc_filters();
            django_datatables.DataTables[table_id].exec_filter('refresh')
        }

        function b_r(button) {
            var command = $(button).attr('data-command');
            var row_id = $(button).closest('tr').attr('id');
            var table_id = $(button).closest('table').attr('id');
            if (command === undefined){
                command = 'column'
            }
            var column = DataTables[table_id].table.api().cell($(button).closest('td')).index().column;
            DataTables[table_id].send_row(command, row_id, column);
        }

        function cell_text(datatable, value) {
            // A table escaping its cells hands the page each one as html ('O&#x27;Brien &amp; Co'); an input
            // wants the text it stands for, or an edit would save the entities. A table that does not escape
            // hands it the text itself, which may hold an entity somebody typed.
            if (!datatable.initsetup.escape_cells || typeof value !== 'string') return value
            var decoder = document.createElement('textarea')
            decoder.innerHTML = value
            return decoder.value
        }

        function make_edit(span) {
            var table_id = $(span).closest('table').attr('id');
            var datatable = django_datatables.DataTables[table_id]
            var cell = $(span).closest('td');
            var cell_index = datatable.table.api().cell($(cell)).index();
            var options = datatable.initsetup.colOptions[cell_index.column].edit_options
            $(cell).html(datatable.initsetup.colOptions[cell_index.column].input_html)
            var inp = $(cell).children()[0]
            if (inp.nodeName == 'SELECT'){
                $(inp).val(cell_text(datatable, datatable.table.api().row(cell_index.row).data()[cell_index.column][0]))
                if (options !== null && options.select2){
                    $(inp).select2(
                            {minimumResultsForSearch: 10}
                    );
                    $(inp).on('select2:close', function (){
                        django_datatables.row_send(inp)
                    })
                    $(inp).select2('open');
                }
            } else{
                $(inp).val(cell_text(datatable, datatable.table.api().row(cell_index.row).data()[cell_index.column]))
            }
            $(inp).focus();
        }

        function row_send(button) {
            var command = $(button).attr('data-command');
            var row_id = $(button).closest('tr').attr('id');
            var table_id = $(button).closest('table').attr('id');
            var datatable = django_datatables.DataTables[table_id];
            var row_data = datatable.table.api().row('#' + row_id).data();
            var changed = [];
            var row = $('#' + row_id)
            $('input, select', row).each(function () {
                var cell_index = datatable.table.api().cell($(this).closest('td')).index();
                if (this.nodeName=='SELECT'){
                    if (cell_text(datatable, row_data[cell_index.column][0]) != $(this).val()) {
                        changed.push(cell_index.column);
                        row_data[cell_index.column] = [$(this).val(), $("option:selected", $(this)).text()];
                    }
                } else if (this.nodeName=='INPUT'){
                    if (cell_text(datatable, row_data[cell_index.column]) != $(this).val()) {
                        changed.push(cell_index.column);
                        row_data[cell_index.column] = $(this).val();
                    }
                }
            });
            if (changed.length) {
                var data = {
                    'row': 'edit', 'row_data': JSON.stringify(row_data), 'row_no': row_id, 'table_id': table_id ,
                    'changed': changed
                };
                ajax_helpers.post_json({data: data});
            } else {
                django_datatables.DataTables[table_id].table.api().row('#' + row_id).invalidate();
            }
        }

        ajax_helpers.command_functions.delete_row = function (command) {
            DataTables[command.table_id].table.api().row('#' + command.row_no).remove()
            DataTables[command.table_id].table.api().draw(false)
        }

        function shown_selected(table_id) {
            // The selected rows the filters still show. A selection outlives a change of filter -- which is
            // what lets a picker gather rows from several searches -- so "Select all" followed by filtering
            // some rows away leaves those rows selected but out of sight. A server-side table holds only the
            // current page and cannot tell a filtered-out row from one on another page, so it keeps them all.
            var datatable = django_datatables.DataTables[table_id];
            if (datatable.initsetup.tableOptions.serverSide) {
                return datatable.selected;
            }
            var shown = datatable.table.api().column(0, {"filter": "applied"}).data().toArray().map(String);
            return datatable.selected.filter(function (id) {
                return shown.indexOf(String(id)) !== -1;
            });
        }

        ajax_helpers.command_functions.send_selected = function (command) {
            // shown_only: act on what the user can see, for a bulk action on a list rather than a picker.
            var ids = command.shown_only ? shown_selected(command.table_id)
                : django_datatables.DataTables[command.table_id].selected;
            if (command.data === undefined) {
                data = {};
            } else {
                data = command.data;
            }
            data.column_data = JSON.stringify(ids);
            data.ajax_method = command.method;
            data.table_id = command.table_id;
            ajax_helpers.post_json({data: data});
        };

        ajax_helpers.command_functions.refresh_row = function(command){
            if (command.data === undefined){
                ajax_helpers.post_json({data: {row: 'refresh', row_no: command.row_no, table_id: command.table_id}});
            } else {
                DataTables[command.table_id].table.api().row('#' + command.row_no).data(command.data).invalidate()
            }
        }

        ajax_helpers.command_functions.refresh_rows = function(command){
            if (command.rows === undefined){
                ajax_helpers.post_json({data: {row: 'refresh_many', row_nos: command.row_nos, table_id: command.table_id}});
                return;
            }
            var table = DataTables[command.table_id];
            if (table === undefined) {
                return;
            }
            var api = table.table.api();
            var changed = false;
            Object.keys(command.rows).forEach(function (row_no) {
                var row = api.row('#' + row_no);
                if (row.any()) {
                    row.data(command.rows[row_no]).invalidate();
                    changed = true;
                }
            });
            var serverSide = table.initsetup && table.initsetup.tableOptions && table.initsetup.tableOptions.serverSide;
            if (changed && !serverSide) {
                api.draw(false);
            }
        }

        ajax_helpers.command_functions.send_column = function (command) {
            if (command.data === undefined) {
                command.data = {};
            }
            DataTables[command.table_id].send_column(command.method, command.column, command.data);
        };

        ajax_helpers.command_functions.reload_table = function(command){
            if (DataTables[command.table_id].initsetup.tableOptions.serverSide) {
                // Force the next request to recompute the facet counts; the
                // client-side calc rebuild below only suits full datasets.
                DataTables[command.table_id].last_filter_signature = null;
                DataTables[command.table_id].table.api().ajax.reload(null, false);
                return;
            }
            DataTables[command.table_id].table.api().ajax.reload(null, false);
            $('#' + command.table_id).off('xhr.dt')
            $('#' + command.table_id).on('xhr.dt', function (e, settings, json, xhr) {
                // DataTables fires xhr.dt with no json when the request was aborted or failed --
                // a page that moves on mid-load aborts it -- and there is nothing to act on.
                if (!json) {
                    return;
                }
                if (json.ajax_commands != undefined){
                    ajax_helpers.process_commands(json.ajax_commands)
                }
                DataTables[command.table_id].filters.forEach(function (filter) {
                    if (filter.filter_calcs != undefined) {
                        filter.filter_calcs.calcs = {};
                        filter.filter_calcs.count = 0;
                        filter.filter_calcs.sorted_keys = null;
                    }
                });
                DataTables[command.table_id].table.api().rows().data().each(function (row) {
                })
                for (var r = 0; r < json.data.length; r++) {
                    DataTables[command.table_id].filters.forEach(function (filter) {
                        if (filter.filter_calcs != undefined) {
                            filter.filter_calcs.init_calcs(json.data[r]);
                        }
                    });
                }
                DataTables[command.table_id].exec_filter('html')
            })
        }

        // A full or blocked localStorage throws, and a table must still draw without its saved state.
        function store_state(key, value) {
            try {
                localStorage.setItem(key, value);
            } catch (e) {
                try {
                    Object.keys(localStorage).forEach(function (k) {
                        if (k !== key && (k.indexOf('Datatable_') === 0 || k.indexOf('DataTables_') === 0)) {
                            localStorage.removeItem(k);
                        }
                    });
                    localStorage.setItem(key, value);
                } catch (e) {
                }
            }
        }

        function read_state(key) {
            try {
                var data = localStorage.getItem(key);
                return data ? JSON.parse(data) : null;
            } catch (e) {
                return null;
            }
        }

        ajax_helpers.command_functions.get_datatable_state = function(command){
            command.data.val = JSON.stringify(django_datatables.DataTables[command.table_id].table.api().state());
            ajax_helpers.post_json({url:command.url, data: command.data});
        };

        ajax_helpers.command_functions.restore_datatable = function (command) {
            state = JSON.parse(command.state)
            state.time = new Date().getTime()
            state.state_id = command.state_id
            store_state('DataTables_' + command.table_id + '_' + location.pathname, JSON.stringify(state));
        };

        var utilities = {

            numberWithCommas: function(x, decimal_places=0) {
                return x.toFixed(decimal_places).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
            },

            // Text, escaped to go into markup as text: for a label the server sends as it is stored.
            escape_html: function (text) {
                return String(text).replace(/[&<>"']/g, function (character) {
                    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#x27;'}[character]
                })
            },
        }

        var columnsearch = function (settings, data, dataIndex, row_data) {
            if (settings.sTableId in DataTables) {
                for (var f = 0; f < DataTables[settings.sTableId].filters.length; f++) {
                    if (!DataTables[settings.sTableId].filters[f].filter(row_data)) return false
                }
                return true
            }
            return true
        }
        $.fn.dataTable.ext.search.push(columnsearch)

        function init_setup(table_id) {
            if (typeof (setup[table_id]) === 'undefined')
                setup[table_id] = {}
        }

        function add_to_setup_list(table_id, setup_type, value) {
            init_setup(table_id)
            if (typeof (setup[table_id][setup_type]) === "undefined") {
                setup[table_id][setup_type] = []
            }
            setup[table_id][setup_type].push(value)
        }

        function add_to_setup(table_id, setup_key, value) {
            init_setup(table_id)
            if (typeof (setup[table_id].datatable_setup) === "undefined") {
                setup[table_id].datatable_setup = {}
            }
            setup[table_id].datatable_setup[setup_key] = value
        }

        function add_filter(table_id, filter) {
            add_to_setup_list(table_id, 'filters', filter)
        }

        function add_plugin(table_id, plugin) {
            add_to_setup_list(table_id, 'plugins', plugin)
        }

        function FilterCalcs(column_no) {
            this.column = column_no
            this.calcs = {}
            this.count = 0
            this.sorted_keys = null

            this.sort_keys = function* () {
                if (this.sorted_keys == null) {
                    this.sorted_keys = []
                    for (var i in this.calcs) {
                        this.sorted_keys.push(i)
                    }
                    this.sorted_keys.sort()
                }
                for (i = 0; i < this.sorted_keys.length; i++) {
                    yield this.sorted_keys[i]
                }
            }

            this.badge_string = function (key) {
                let result = this.calcs[key]
                if (result == undefined){
                    return '-'
                }
                else if (result[0] === result[1]) {
                    return result[0].toString()
                } else {
                    return result[0].toString() + ' / ' + result[1].toString()
                }
            }

            this.badge_colour = function (key) {
                if (this.calcs[key] == undefined){
                    return ['badge-secondary', 'badge-primary']
                }
                else if (this.calcs[key][0] > 0) {
                    return ['badge-primary', 'badge-secondary']
                } else {
                    return ['badge-secondary', 'badge-primary']
                }
            }

            this.get_key = function (row) {
                var value = row[this.column]
                if (value === "") value = 'null'
                return value
            }

            this.get_value = function (row) {
                return 1;
            }

            this.init_calcs = function (row) {
                var value = this.get_value(row)
                this.count += 1
                let key = this.get_key(row);
                if (!Array.isArray(key)) {
                    key = [key]
                }
                for (var k = 0; k < key.length; k++) {
                    if (key[k] in this.calcs) {
                        this.calcs[key[k]][1] += value
                    } else {
                        this.calcs[key[k]] = [0, value]
                    }
                }
            }

            this.clear_calcs = function () {
                for (var i in this.calcs) {
                    this.calcs[i][0] = 0
                }
            }

            this.add_calcs = function (row) {
                var value = this.get_value(row)
                var item = this.get_key(row)
                if (Array.isArray(item)) {
                    for (var i = 0; i < item.length; i++) {
                        this.calcs[item[i]][0] += value
                    }
                } else {
                    this.calcs[item][0] += value
                }
            }
        }

        function FilterBase(column_no, html_id, options) {
            this.column_no = column_no
            this.html_id = html_id
            this.options = options
            this.filter_data = [];
            this.filter_calcs = new django_datatables.FilterCalcs(this.column_no)
        }

        FilterBase.prototype.save_state = function (data) {
            try {
                data.columns[this.column_no][this.storage_key] = this.save_data()
            } catch (e) {
                console.log(e)
            }
        }

        FilterBase.prototype.this_fn = function (call_function, parameter) {
            var this_filter = this
            return function () {
                this_filter[call_function](parameter, this)
            }
        }

        FilterBase.prototype.restore_state = function (data) {
            try {
                var state_data = this.pTable.table.api().state.loaded().columns[this.column_no][this.storage_key]
            } catch (e) {
                return
            }
            if (typeof (state_data) !== 'undefined') {
                this.load_state(state_data)
            }

        }
        FilterBase.prototype.this_fn_parameter = function (call_function) {
            var this_filter = this
            return function (param) {
                return this_filter[call_function](param)
            }
        }

        FilterBase.prototype.init = function (table) {
            this.pTable = table;
        }

        FilterBase.prototype.refresh = function () {
        }

        FilterBase.prototype.set_status_class = function (status) {
            var element = $("#" + this.html_id)
            switch (status) {
                case 'all':
                    element.removeClass('filter-none filter-active')
                    element.addClass('filter-all')
                    break;
                case 'none':
                    element.removeClass('filter-active filter-all')
                    element.addClass('filter-none')
                    break;
                default:
                    element.removeClass('filter-none filter-all')
                    element.addClass('filter-active')
            }
        }

        FilterBase.prototype.set_badge = function (badge, key) {
            var colours = this.filter_calcs.badge_colour(key)
            $(badge).addClass(colours[0])
            $(badge).removeClass(colours[1])
            $(badge).html(this.filter_calcs.badge_string(key))
        }


        function PivotFilter(column_no, html_id, options) {

            this.storage_key = 'pivot_filter'
            django_datatables.FilterBase.call(this, column_no, html_id, options)

            this.load_state = function (state_data) {
                $('.filtercheck', '#' + this.html_id).each(function () {
                    $(this).prop('checked', state_data[$(this).attr('data-value')])
                })
            }

            this.save_data = function () {
                let pivot_data = {}
                $(".filtercheck", '#' + this.html_id).each(function () {
                    pivot_data[$(this).attr('data-value')] = $(this).prop('checked')
                })
                return pivot_data
            }

            this.filter = function (data) {
                var col_data = data[this.column_no]
                if (typeof (col_data) === 'number') col_data = col_data.toString();
                if (this.filter_data.indexOf(col_data) < 0) {
                    if (col_data == "" || col_data == null) {
                        if (this.filter_data.indexOf("null") < 0) return false
                    } else return false
                }
                return true
            }

            this.refresh = function () {
                var this_filter = this
                $(".badge", '#' + this.html_id).each(function () {
                    this_filter.set_badge(this, decodeURI($(this).attr("data-value")))
                })
            }

            this.buildfilter = function (refresh) {
                this.filter_data = [];
                var checkboxes = $(".filtercheck:checked", '#' + this.html_id)
                for (var c = 0; c < checkboxes.length; c++) {
                    this.filter_data.push(decodeURI($(checkboxes[c]).attr("data-value")))
                }
                if (this.filter_data.length === Object.keys(this.filter_calcs.calcs).length) {
                    status = 'all'
                } else if (this.filter_data.length === 0) {
                    status = 'none'
                } else {
                    status = ''
                }
                this.set_status_class(status)
                if (refresh) {
                    this.pTable.table.api().draw();
                }
            }

            this.html = function () {
                var htmldata = ''
                var filter = this
                for (var k of this.filter_calcs.sort_keys()) {
                    // The key goes into data-value through the page's HTML parser, which decodes entities: a
                    // cell escaped for the page ('Paint &amp; Finish') came back off its checkbox as
                    // 'Paint & Finish' and matched none of its rows. encodeURI already encodes <, >, " and %,
                    // so escaping the & hands the key back as written. One pass fills both placeholders, so
                    // neither is looked for in a value written in place of the other.
                    var key = encodeURI(k).replace(/&/g, '&amp;')
                    htmldata += this.options.htmlcheckbox.replace(/%([16])/g, function (placeholder, number) {
                        return number === '1' ? filter.label(k) : key
                    })
                }
                var context = $('#' + this.html_id)
                $('.filter-content', context).html(htmldata)
                $(".filtercheck", context).change(this.this_fn('buildfilter', true))
                $(".all-check", context).click(this.this_fn('checkall', true))
                $(".none-check", context).click(this.this_fn('checkall', false))
                this.restore_state()
                this.buildfilter(false)
            }

            // A key as its checkbox is labelled. Here a key is a cell, which reaches the page escaped when the
            // table escapes its cells, so it is written as it is; a server's keys are its stored values.
            this.label = function (key) {
                return key
            }

            this.checkall = function (checked) {
                $("#" + this.html_id + " .filtercheck").each(function () {
                    $(this).prop('checked', checked)
                }).promise().done(this.this_fn('buildfilter', true));
            }

            this.clear = function () {
                const self = this
                $("#" + this.html_id + " .filtercheck").each(function () {
                    $(this).prop('checked', true)
                }).promise().done(function () {
                    try {
                        state_data = self.pTable.initsetup.colOptions[self.column_no].initial_filter
                        self.load_state(state_data);
                        self.buildfilter(true)
                    } catch (e) {
                        self.buildfilter(true)
                    }
                })
            }
        }

        PivotFilter.prototype = Object.create(FilterBase.prototype);

        // Pivot filter for serverSide tables: filtering happens in the Django
        // ORM and the [filtered / total] counts arrive in the json 'facets'
        // key, so the row predicate always passes and the checkbox DOM is
        // built from server-supplied counts instead of in-browser rows.
        function ServerPivotFilter(column_no, html_id, options) {

            PivotFilter.call(this, column_no, html_id, options)
            this.is_server_filter = true
            this.facets_loaded = false
            this.dom_built = false

            this.filter = function (data) {
                return true
            }

            // The keys are the server's values as stored, not cells, so each is written as text: a name
            // typed with a tag ran when the filter was drawn.
            this.label = utilities.escape_html

            var pivot_html = this.html
            this.html = function () {
                // The checkbox list is built from facet counts; wait for them.
                if (!this.facets_loaded) return
                pivot_html.call(this)
                this.dom_built = true
            }

            this.set_facets = function (data) {
                if (data === null) {
                    $('.filter-content', '#' + this.html_id).html('<i>Too many values to filter</i>')
                    return
                }
                this.filter_calcs.calcs = data
                this.filter_calcs.sorted_keys = null
                this.facets_loaded = true
                if (!this.dom_built) {
                    this.html()
                } else {
                    this.refresh()
                }
            }

            this.server_state = function (loaded_state) {
                if (this.dom_built) {
                    if (this.filter_data.length === Object.keys(this.filter_calcs.calcs).length) return null
                    return {type: 'pivot', values: this.filter_data}
                }
                // Before the DOM exists derive the selection from the saved
                // {encoded_value: checked} map.
                try {
                    var saved = loaded_state.columns[this.column_no][this.storage_key]
                } catch (e) {
                    return null
                }
                if (saved == null) return null
                var values = []
                var all_checked = true
                for (var key in saved) {
                    if (saved[key]) {
                        values.push(decodeURI(key))
                    } else {
                        all_checked = false
                    }
                }
                if (all_checked) return null
                return {type: 'pivot', values: values}
            }
        }

        ServerPivotFilter.prototype = Object.create(PivotFilter.prototype);

        var column_render = function (column, render_functions, tablesetup) {
            var rf = []
            for (var r = 0; r < render_functions.length; r++) {
                rf.push(new django_datatables.data_processing[render_functions[r].function](column, render_functions[r], tablesetup))
            }
            return function (data, type, row, meta) {
                data = rf[0].process(data, type, row, meta)
                for (r = 1; r < rf.length; r++) {
                    data = rf[r].process(data, type, row, meta)
                }
                return data
            }
        }

        var BaseProcessAjaxData = function (column, params, table) {
            this.column = column
            this.table_id = table.table_id
            if (table.initsetup.colOptions[column].field_array == true) {
                this.field_array = true
            }
            if (typeof params.column === 'string') {
                var column_index = params.column.split(':')
                params.column = table.find_column(column_index[0])
                if (column_index.length > 1) {
                    params.index = parseInt(column_index[1])
                }
            } else if  (params.column === undefined) {
                params.column = column
            }
            if (params.var != undefined) {
                if (Array.isArray(params.var)) {
                    this.reg_exp = []
                    for (var i = 0; i < params.var.length; i++) {
                        this.reg_exp.push(RegExp(params.var[i], 'g'))
                    }
                } else {
                    this.reg_exp = RegExp(params.var, 'g')
                }
            }
            if (params.null_value === undefined){
                this.null_value = ''
            }
            else{
                this.null_value = params.null_value
            }
            this.params = params
            if (table.initsetup.colOptions[this.column].lookup != undefined) {
                this.lookup = {}
                for (var lv = 0; lv < table.initsetup.colOptions[this.column].lookup.length; lv++) {
                    this.lookup[table.initsetup.colOptions[this.column].lookup[lv][0]] = table.initsetup.colOptions[this.column].lookup[lv][1]
                }
            }
        }

        BaseProcessAjaxData.prototype.determine_value = function (value) {
            if (this.field_array && value != null && this.params.index != undefined){
                return value[this.params.index]
            }
            return value
        }

        BaseProcessAjaxData.prototype.determine_html = function (value, current) {
            if (value == null) {
                return this.null_value;
            }
            if (this.params.gte != undefined && value >= this.params.gte){
                return this.params.alt_html
            }
            else if (this.params.eq != undefined && value == this.params.eq){
                return this.params.alt_html
            }
            if (this.params.html == undefined)
                return String(current)
            return this.params.html
        }

        BaseProcessAjaxData.prototype.process = function (column_data, type, row, meta) {
            if (Array.isArray(column_data) && !this.field_array) {
                var column_val = []
                for (var a = 0; a < column_data.length; a++) {
                    if (this.params.column === meta.col) {
                        column_val[a] = this.convert(column_data[a], row[this.params.column][a], meta, row)
                    } else {
                        column_val[a] = this.convert(column_data[a], row[this.params.column], meta, row)
                    }
                }
                return column_val.join(' ')
            } else {
                return this.convert(column_data, row[this.params.column], meta, row, type)
            }
        }

        var data_processing = {
            Row: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (params.html === undefined) {
                    this.convert = function (current, value, meta, row) {
                        return current.replace(params.var, meta.settings.rowId(row))
                    }
                } else {
                    this.convert = function (current, value, meta, row) {
                        return params.html.replace(params.var, meta.settings.rowId(row))
                    }
                }
            },

            Base64Row: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (params.html === undefined) {
                    this.convert = function (current, value, meta, row) {
                        return current.replace(params.var, meta.settings.rowId(row))
                    }
                } else {
                    this.convert = function (current, value, meta, row) {
                        return params.html.replace(params.var, btoa(JSON.stringify(row)).replace(/\//g, '_').replace(/\+/g, '_'))
                    }
                }
            },

            Replace: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (Array.isArray(this.reg_exp) && table.initsetup.colOptions[column].field_array){
                    this.convert = function (current, value) {
                        var html = this.determine_html(value, current)
                        try {
                            for (var v = 0; v < this.reg_exp.length; v++) {
                                html = html.replace(this.reg_exp[v], this.determine_value(value[v]))
                            }
                            return html
                        } catch (e) {
                            return ''
                        }
                    }.bind(this)
                } else {
                    this.convert = function (current, value) {
                        var convert_value = this.determine_value(value)
                        return this.determine_html(convert_value, current).replace(this.reg_exp, convert_value)
                    }.bind(this)
                }
            },

            SelectedReplace: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (this.params.not_selected === undefined){
                    this.params.not_selected = ''
                }
                this.convert = function (current, value) {
                    if (django_datatables.DataTables[this.table_id].selected.indexOf(value) != -1){
                        default_value = this.params.selected
                    } else {
                        default_value = this.params.not_selected
                    }
                    return current.replace(this.reg_exp, default_value)
                }.bind(this)
            },

            ReplaceLookup: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (Array.isArray(this.reg_exp)) {
                    this.convert = function (current, value) {
                        var html = this.params.html
                        for (var v = 0; v < this.reg_exp.length; v++) {
                            html = html.replace(this.reg_exp[v], this.lookup[value][v])
                        }
                        return html
                    }
                } else {
                    this.convert = function (current, value) {
                        var convert_value = this.determine_value(value)
                        return this.determine_html(convert_value, current).replace(this.reg_exp, this.lookup[convert_value])
                    }.bind(this)
                }
            },

            Html: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                this.convert = function () {
                    return params.html
                }
            },

            ValueInColumn: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                var new_value
                this.convert = function (current, value) {
                    if (value.indexOf(params.value) >= 0) {
                        new_value = params.choices[0]
                    } else {
                        new_value = params.choices[1]
                    }
                    if (params.html === undefined) {
                        return current.replace(params.var, new_value)
                    } else {
                        return params.html.replace(params.var, new_value)
                    }
                }.bind(this)

            },

            MergeArray: function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if (params.separator == undefined){
                    this.separator = ' '
                } else{
                    this.separator = params.separator
                }
                if (params.default){
                    this.convert = function (current, row) {
                        try {
                            var return_val = current.slice(0, current.length - 1).filter(function (l) {
                                return l != '' && l != null;
                            }).join(this.separator)
                        } catch (e) {
                            return ''
                        }
                        if (return_val == '' && current[current.length - 1] != null && current[current.length - 1].length > 0) {
                            return current[current.length - 1]
                        }
                        return return_val
                    }.bind(this)
                } else{
                    this.convert = function (current, row) {
                        try {
                            return current.filter(function (l) {
                                return l != '' && l != null;
                            }).join(this.separator)
                        } catch (e) {
                            return ''
                        }
                    }.bind(this)
                }
            },

            currency:  function (column, params, table) {
                django_datatables.BaseProcessAjaxData.call(this, column, params, table)
                if(params.decimal_places === undefined) {
                    params.decimal_places = 2;
                }
                if(params.locale === undefined) {
                    params.locale = "en-GB";
                }
                this.convert = function (current, value, meta, row, type){
                    var colour = null;
                    if(Array.isArray(current)) {
                        if(params.multi_currency===true){
                            params.currency_code = current[1];
                            current = current[0];
                        } else {
                            colour = current[1];
                            current = current[0];
                        }
                    }
                    if (current === null) {
                        return ''
                    }
                    if (type === 'display' || type === 'filter') {
                        value = parseFloat(current).toLocaleString(params.locale,
                            {style: "currency", currency: params.currency_code,
                                    minimumFractionDigits: params.decimal_places
                            });
                        if (colour) {
                            value = `<span style="color: ${colour}">${value}</span>`;
                        }
                        return value;
                    }
                    return current
                }.bind(this)
            }
        }

        for (var dp in data_processing) {
            data_processing[dp].prototype = Object.create(BaseProcessAjaxData.prototype);
        }

        function PythonTable(html_id, tablesetup) {

            this.initsetup = tablesetup
            this.filters = []
            this.plugins = []
            this.table_id = html_id
            this.selected = []
            // serverSide facet state: facets arriving before initComplete are
            // buffered; the signature decides when to request fresh counts.
            this.pending_facets = null
            this.last_filter_signature = null

            django_datatables.DataTables[html_id] = this
            for (var i = 0; i < tablesetup.colOptions.length; i++) {
                if (tablesetup.colOptions[i]['render'] != undefined) {
                    tablesetup.tableOptions.columnDefs[i].render = new django_datatables.column_render(i, tablesetup.colOptions[i]['render'], this)
                }
            }

            this.postInit = function () {
                this.table = $('#' + html_id).dataTable()
                for (var c=0; c<this.initsetup.colOptions.length;c++){
                    this.table.api().column(c).visible(this.initsetup.colOptions[c].hidden != true, false)
                }
                this.table.api().on('stateSaveParams.dt', function (e, settings, data) {
                    this.exec_filter('save_state', data)
                    for (var c=0;c < data.columns.length;c++){
                        data.columns[c].visible = this.initsetup.colOptions[c].hidden != true;
                    }
                    data['session_id'] = tablesetup.session_id
                }.bind(this))
                if (typeof (django_datatables.setup[html_id].filters) !== 'undefined') {
                    this.filters = django_datatables.setup[html_id].filters
                    django_datatables.setup[html_id].filters = []
                }
                if (typeof (django_datatables.setup[html_id].plugins) !== 'undefined') {
                    this.plugins = django_datatables.setup[html_id].plugins
                    django_datatables.setup[html_id].plugins = []
                }
                this.exec_filter('init', this)
                if (!tablesetup.tableOptions.serverSide) {
                    // Server-side tables only hold one page of rows; counts
                    // come from the server via json.facets instead.
                    this.init_filters()
                }
                this.exec_filter('html')
                var state_data = this.table.api().state.loaded()
                this.exec_plugins('init', this, state_data)
                this.table.api().on('search', function () {
                    this.exec_filter('reset')
                }.bind(this));

                var on_draw = function () {
                    if (!tablesetup.tableOptions.serverSide) {
                        this.proc_filters(this)
                    }
                    this.exec_filter('refresh')
                    this.exec_plugins('refresh', this)
                    $('form input', this.table).keydown(function (e) {
                        if (e.keyCode === 38) {
                            $(e.target).closest('tr').prev().find('input').focus();
                            e.preventDefault();
                        }
                        if (e.keyCode === 13 || e.keyCode === 40) {
                            $(e.target).closest('tr').next().find('input').focus();
                            e.preventDefault();
                        }
                    });
                }.bind(this)
                this.table.api().on('draw', on_draw);
                this.exec_filter('reset')
                if (tablesetup.tableOptions.serverSide) {
                    // Facets from the first ajax response arrive before
                    // initComplete; apply them now that pTable/state exist.
                    if (this.pending_facets) {
                        this.apply_facets(this.pending_facets)
                        this.pending_facets = null
                    }
                    // In server-side mode draw() would trigger a second ajax request;
                    // run the draw actions directly to prime plugins and bindings.
                    on_draw()
                } else {
                    this.table.api().draw()
                }
            }.bind(this)

            this.set_key = function (settings, data) {
                data.columns.forEach((item, i) => {
                    item.name = tablesetup.tableOptions.columnDefs[i].name;
                });
                store_state(tablesetup.local_storage_key, JSON.stringify(data));
            }

            var sort_by_column_number = function (data) {
                if (!data || !Array.isArray(data.order)) {
                    return data;
                }
                var columns = tablesetup.tableOptions.columnDefs || [];
                var saved_sorts = data.order.length;
                data.order = data.order.filter(function (sort) {
                    if (!Array.isArray(sort)) {
                        return false;
                    }
                    if (typeof sort[0] === 'string') {
                        for (var i = 0; i < columns.length; i++) {
                            if (columns[i].name === sort[0]) {
                                sort[0] = i;
                                break;
                            }
                        }
                    }
                    return Number.isInteger(sort[0]) && sort[0] >= 0 && sort[0] < columns.length;
                });
                if (saved_sorts && !data.order.length) {
                    delete data.order;
                }
                return data;
            }

            var state_for_these_columns = function (data) {
                var columns = tablesetup.tableOptions.columnDefs || [];
                if (data && Array.isArray(data.columns) && data.columns.length !== columns.length) {
                    return null;
                }
                return sort_by_column_number(data);
            }

            this.get_key = function (settings) {
                var data = read_state(tablesetup.local_storage_key);
                if (data && tablesetup.session_id == data.session_id) {
                    return state_for_these_columns(data);
                }
                return tablesetup.state ? state_for_these_columns(tablesetup.state) : null;
            }

            var dataTable_setup = {
                /*  stripeClasses:['a', 'a'], */
                orderCellsTop: true,
                pageLength: 25,
                fixedHeader: true,
                orderClasses: false,
                stateSave: true,
                deferRender: true,
                dom: 'rtip',
                initComplete: this.postInit,
                stateSaveCallback: this.set_key,
                stateLoadCallback: this.get_key,
                stateDuration:0
            }
            if (tablesetup.tableOptions.data === undefined) {
                var csrf = ajax_helpers.getCookie('csrftoken');
                var url;
                if (tablesetup.tableOptions.ajax_url !== undefined){
                    url = tablesetup.tableOptions.ajax_url
                } else {
                    url = window.location.pathname + window.location.search
                }
                if (tablesetup.tableOptions.serverSide) {
                    // Server-side mode: DataTables generates draw/start/length/search/order
                    // params and calls the data function to merge them with our custom fields.
                    dataTable_setup.ajax = {
                        'url': url,
                        "type": "POST",
                        "data": function (d) {
                            d.csrfmiddlewaretoken = csrf;
                            d.table_id = html_id;
                            d.datatable_data = true;
                            var p_table = django_datatables.DataTables[html_id];
                            d.js_filter_state = JSON.stringify(p_table.get_server_filter_state());
                            // Facet counts only change when the filter/search
                            // state does; skip them on paging/sorting draws.
                            var signature = d.js_filter_state + '|' + d.search.value;
                            for (var c = 0; c < d.columns.length; c++) {
                                signature += '|' + d.columns[c].search.value;
                            }
                            if (signature !== p_table.last_filter_signature) {
                                p_table.last_filter_signature = signature;
                                if (tablesetup.tableOptions.deferred_facets) {
                                    // fetched in their own request once the rows are back (xhr.dt below)
                                    p_table.facets_request = Object.assign({}, d, {facets_only: 1});
                                } else {
                                    d.need_facets = 1;
                                }
                            }
                            return d;
                        }
                    }
                } else {
                    dataTable_setup.ajax = {
                        'url': url,
                        "type": "POST",
                        "data": {"csrfmiddlewaretoken": csrf, table_id: html_id, datatable_data: true}
                    }
                }
            }

            if (tablesetup.tableOptions.column_id !== undefined && tablesetup.tableOptions.column_id != null) {
                dataTable_setup.rowId = function (row) {
                    return 'i' + row[tablesetup.tableOptions.column_id];
                }
            }
            Object.assign(dataTable_setup, tablesetup.tableOptions)
            init_setup(html_id)
            if (django_datatables.setup[html_id].datatable_setup != undefined){
                Object.assign(dataTable_setup, django_datatables.setup[html_id].datatable_setup)
            }
            if (dataTable_setup.ajax !== undefined) {
                // The loading message before the table (table.html) goes as soon as DataTables has built it, but a
                // table that asks for its rows by ajax is built empty and waits for them -- a second or more on a big
                // table -- with DataTables' loadingRecords text in its body. That text takes the same spinner, so the
                // wait reads as one. The spinner is added to whatever text DataTables has settled on -- the table's
                // own, a translation file's (language.url) or the page's default -- so it is added at preInit, which
                // comes after the translation file has loaded and before the first draw. Set here as the table's own
                // text instead, it would win over the other two. An empty text stays empty. DataTables writes the
                // text into the cell as html, so markup in it is kept as it was.
                $('#' + this.table_id).one('preInit.dt', function (e, settings) {
                    var loading = settings.oLanguage.sLoadingRecords
                    if (loading) {
                        settings.oLanguage.sLoadingRecords = '<span class="datatable-loading-records">' +
                            '<span class="datatable-loading-spinner" aria-hidden="true"></span>' + loading + '</span>'
                    }
                })
            }
            var sticky_header = dataTable_setup.sticky_header
            if (sticky_header !== undefined && sticky_header !== null && sticky_header !== false) {
                // The column headings stay in view while the rows scroll under them (datatables.css). The classes go
                // on at preInit, once DataTables has built the table and before the first draw, so the headings never
                // draw unstuck first. What sticks is marked itself, whatever a dom string or a layout wraps it in:
                // the box DataTables keeps the headings in when the table scrolls (scrollX, scrollY), else the
                // thead, which is watched for when it is stuck (watch_stuck_thead).
                //
                // true leaves where they stop to the page's --dt-sticky-header-top. A number, or a string of one, is
                // pixels; any other string must be a CSS length. Either is the table's own and wins over the page's.
                // Anything else would leave the headings' top invalid or auto, and they would not stick at all, so it
                // is refused, with a warning, for the page's. A length is what fits in calc(): that takes 4rem, 10%,
                // calc(...) and var(...), and refuses auto, the CSS-wide keywords (inherit, unset...) and words.
                var sticky_top = null
                if (typeof sticky_header === 'number') {
                    sticky_top = sticky_header + 'px'
                } else if (typeof sticky_header === 'string' && sticky_header.trim() !== '') {
                    if (/^\s*-?(\d+\.?\d*|\.\d+)\s*$/.test(sticky_header)) {
                        sticky_top = sticky_header.trim() + 'px'
                    } else if (window.CSS && CSS.supports('top', 'calc(' + sticky_header + ')')) {
                        sticky_top = sticky_header
                    } else {
                        console.warn('sticky_header: "' + sticky_header + '" is not a CSS length; using the page\'s ' +
                            '--dt-sticky-header-top')
                    }
                }
                $('#' + this.table_id).one('preInit.dt', function (e, settings) {
                    var container = settings.nTableWrapper
                    container.classList.add('dt-sticky-header')
                    if (sticky_top !== null) {
                        container.style.setProperty('--dt-sticky-header-top', sticky_top)
                    }
                    if (settings.nScrollHead) {
                        settings.nScrollHead.classList.add('dt-sticky-header-target')
                    } else {
                        settings.nTHead.classList.add('dt-sticky-header-target')
                        watch_stuck_thead(settings)
                    }
                })
            }
            if (dataTable_setup.resizable_columns) {
                // At preInit the table is built and its saved state read, and nothing is drawn yet.
                $('#' + this.table_id).one('preInit.dt', function (e, settings) {
                    resizable_columns(settings)
                })
            }
            if (typeof (tablesetup.tableOptions.rowGroup) != 'undefined') {
                dataTable_setup['rowGroup'] =
                    {
                        dataSrc: tablesetup.field_ids.indexOf(tablesetup.tableOptions.rowGroup.dataSrc),
                        endRender: function (rows, group) {
                            var sums = Array(rows.data()[0].length).fill('')
                            tablesetup.tableOptions.rowGroup.sumColumns.forEach(
                                function (column) {
                                    var column_no = tablesetup.field_ids.indexOf(column)
                                    var sum = rows.data().pluck(column_no).reduce(
                                        function (a, b) {
                                            return a + parseFloat(b)
                                        }, 0)
                                    sums[column_no] = sum
                                })
                            var sums_row = ''
                            for (var c = 0; c < sums.length; c++) {
                                if (tablesetup.colOptions[c].hidden != true) {
                                    if (typeof (sums[c]) == 'number') {
                                        sums_row += '<td class="dt-right">' + sums[c].toFixed(2) + '</td>'
                                    } else {
                                        sums_row += '<td></td>'
                                    }
                                }
                            }
                            return $('<tr>' + sums_row + '</tr>')
                        },
                        startClassName: 'table-info font-weight-bold',
                        endClassName: 'font-weight-bold white text-right'
                    }
            }

            $('#' + this.table_id).dataTable(dataTable_setup);
            $('#' + this.table_id).on('xhr.dt', function (e, settings, json, xhr) {
                // DataTables fires xhr.dt with no json when the request was aborted or failed --
                // a page that moves on mid-load aborts it -- and there is nothing to act on.
                if (!json) {
                    // A first load that failed leaves the loading row in place, so its spinner stops: nothing more
                    // is on its way. An aborted request is left alone, since ajax.reload() aborts one only to send
                    // another; it is still the aborted request DataTables passes here.
                    if (!xhr || xhr.statusText !== 'abort') {
                        $(this).find('tbody .datatable-loading-spinner').remove();
                    }
                    return;
                }
                if (json.ajax_commands != undefined){
                    ajax_helpers.process_commands(json.ajax_commands)
                }
                var p_table = django_datatables.DataTables[html_id];
                if (json.facets != undefined) {
                    p_table.receive_facets(json.facets)
                }
                if (p_table.facets_request) {
                    p_table.request_facets(url, p_table.facets_request)
                    p_table.facets_request = null
                }
            })
            if (this.initsetup.tableOptions.row_href) {
                $('#' + html_id + ' tbody').on('click', 'tr', function (event) {
                    // Check if the clicked element is a checkbox or if the checkbox is within the clicked td
                    if ($(event.target).is('input[type="checkbox"]') || $(event.target).closest('td').find('input[type="checkbox"]').length > 0) {
                        event.stopPropagation(); // Stop the event from bubbling up
                        return; // Exit the function to prevent navigation
                    }

                    var p_table = django_datatables.DataTables[html_id];
                    var row_id = $(this).attr('id');
                    var row_data = p_table.table.api().row('#' + row_id).data();
                    var href_render = new django_datatables.column_render(0, p_table.initsetup.tableOptions.row_href, p_table);
                    window.location.href = href_render('', null, row_data);
                });
            }
        }

        PythonTable.prototype.exec_filter = function (function_name, data) {
            for (var i = 0; i < this.filters.length; i++) {
                if (function_name in this.filters[i]) {
                    this.filters[i][function_name](data)
                }
            }
        }

        PythonTable.prototype.exec_plugins = function (function_name, data, extra_data) {
            for (var i = 0; i < this.plugins.length; i++) {
                if (function_name in this.plugins[i]) {
                    this.plugins[i][function_name](data, extra_data)
                }
            }
        }

        PythonTable.prototype.init_filters = function () {
            this.table.api().rows().data().each(function (row) {
                this.filters.forEach(function (filter) {
                    if (filter.filter_calcs != undefined) {
                        filter.filter_calcs.init_calcs(row)
                    }
                })
            }.bind(this))
        }

        PythonTable.prototype.proc_filters = function () {
            this.filters.forEach(function (filter) {
                if (filter.filter_calcs != undefined) {
                    filter.filter_calcs.clear_calcs()
                }
            })
            this.table.api().rows({"filter": "applied"}).data().each(function (row) {
                this.filters.forEach(function (filter) {
                    if (filter.filter_calcs != undefined) {
                        filter.filter_calcs.add_calcs(row)
                    }
                })
            }.bind(this))
        }

        PythonTable.prototype.server_filters = function () {
            // Before initComplete the filters still live in the setup list.
            var filters = this.filters
            if (filters.length === 0 && django_datatables.setup[this.table_id] !== undefined &&
                django_datatables.setup[this.table_id].filters !== undefined) {
                filters = django_datatables.setup[this.table_id].filters
            }
            return filters.filter(function (f) {
                return f.is_server_filter === true
            })
        }

        PythonTable.prototype.get_server_filter_state = function () {
            var state = {}
            var loaded_state = this.table ? this.table.api().state.loaded() : this.get_key()
            var server_filters = this.server_filters()
            for (var i = 0; i < server_filters.length; i++) {
                var filter_state = server_filters[i].server_state(loaded_state)
                if (filter_state != null) {
                    var column_name = this.initsetup.tableOptions.columnDefs[server_filters[i].column_no].name
                    state[column_name] = filter_state
                }
            }
            return state
        }

        PythonTable.prototype.receive_facets = function (facets) {
            if (this.table) {
                this.apply_facets(facets)
            } else {
                // First response arrives before initComplete; postInit drains this.
                this.pending_facets = facets
            }
        }

        // deferred_facets: the draw returned only rows, so fetch the counts for the same state.
        PythonTable.prototype.request_facets = function (url, data) {
            var sequence = this.facets_sequence = (this.facets_sequence || 0) + 1
            $.ajax({url: url, type: 'POST', data: data, dataType: 'json'}).done(function (json) {
                // a later filter change has already asked again; these counts are stale
                if (sequence !== this.facets_sequence || json.facets == undefined) return
                this.receive_facets(json.facets)
            }.bind(this))
        }

        PythonTable.prototype.apply_facets = function (facets) {
            var server_filters = this.server_filters()
            for (var i = 0; i < server_filters.length; i++) {
                var column_name = this.initsetup.tableOptions.columnDefs[server_filters[i].column_no].name
                if (column_name in facets && server_filters[i].set_facets != undefined) {
                    server_filters[i].set_facets(facets[column_name])
                }
            }
        }

        PythonTable.prototype.find_column = function (id) {
            for (var j = 0; j < this.initsetup.tableOptions.columnDefs.length; j++) {
                if (this.initsetup.tableOptions.columnDefs[j]['name'] === id) {
                    return j
                }
            }
        }

        PythonTable.prototype.reset_table = function () {
            this.exec_filter('clear')
            this.exec_plugins('clear')
            if (this.initsetup.tableOptions.order !== undefined) {
                this.table.api().order(this.initsetup.tableOptions.order)
            } else {
                this.table.api().order([])
            }
            for (var c=0; c<this.initsetup.colOptions.length;c++){
                this.table.api().column(c).visible(this.initsetup.colOptions[c].hidden != true, false)
            }
            this.table.api().draw()
        }

        PythonTable.prototype.send_row = function (command, row_id, column) {
            var row = this.table.api().row('#' + row_id)
            var row_data = row.data()
            var row_inputs = $('form', row.node()).serialize()
            var data = {
                'row': command, 'row_data': JSON.stringify(row_data), 'row_no': row_id, 'table_id': this.table_id,
                'column': column, 'inputs': row_inputs
            }
            ajax_helpers.post_json({data: data})
        }

        PythonTable.prototype.send_column = function (command, column, data) {
            if (data === undefined) {
                data = {};
            }
            if (this.initsetup.tableOptions.serverSide) {
                // The browser only holds the current page, so a list of column
                // values would truncate the export. Send the last DataTables
                // request state instead; the server rebuilds the filtered
                // queryset from it.
                data.datatable_state = $.param(this.table.api().ajax.params());
                data.column_data = JSON.stringify([]);
            } else {
                var acc = this.table.api().column(this.find_column(column), {"filter": "applied"}).data().reduce(function (acc, current) {
                    acc.push(current);
                    return acc;
                }, []);
                data.column_data = JSON.stringify(acc);
            }
            data.column = command;
            data.table_id = this.table_id;
            ajax_helpers.post_json({data: data});
        };


        return {
            BaseProcessAjaxData,
            data_processing,
            setup,
            add_filter,
            add_plugin,
            DataTables,
            FilterCalcs,
            FilterBase,
            PivotFilter,
            ServerPivotFilter,
            column_render,
            utilities,
            add_to_setup,
            b_r,
            PythonTable,
            make_edit,
            row_send,
            column_select,
            select_item,
            shown_selected,
        }
    }()
}


function rep_options(html, option_dict) {
    for (var o in option_dict) {
        var option = new RegExp('%' + o, 'g')
        html = html.replace(option, option_dict[o])
    }
    return html
}


$(document).ready(function () {
    $.fn.dataTable.moment("DD/MM/YYYY");
    $.fn.dataTable.moment("DD/MM/YYYY HH:mm");
});
