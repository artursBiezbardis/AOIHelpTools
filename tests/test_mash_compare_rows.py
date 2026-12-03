import os
import tempfile
import unittest

from openpyxl import Workbook, load_workbook

from app.repositories.mashFileRepository.exportMashToExcelRepository import ExportToExcelRepository
from app.services.mashFileServices.mashFileService import MashFileService
from view.mashCompareView.mashCompareView import MashCompare


COMPARED = {
    '-PART_NUMBER-': True,
    '-DESCRIPTION-': True,
    '-X_CORD-': True,
    '-Y_CORD-': True,
    '-ROTATION-': True,
    '-SIDE-': True,
}


def component(name, part='PN', description='DESC', x=1.0, y=2.0, rotation=0.0, side='TOP', mount='SMD', kind='R', remarks=''):
    return [name, part, description, x, y, rotation, side, mount, kind, remarks]


def mash(filename, rows):
    return [filename, [row[0] for row in rows], {row[0]: row for row in rows}]


def listed_names(table):
    return [row[1] for row in table if row and row[0]]


class CompareTablesTest(unittest.TestCase):
    def test_difference_list_skips_matching_components(self):
        mash1 = mash('a.xls', [
            component('C1'),
            component('L1', x=1.0),
            component('R1', part='OLD'),
        ])
        mash2 = mash('b.xls', [
            component('C1'),
            component('L1', x=9.0),
            component('R1', part='NEW'),
        ])

        all_table, diff_table, cells = MashFileService().build_compare_tables(mash1, mash2, COMPARED)

        self.assertEqual(listed_names(all_table), ['C1', 'C1', 'L1', 'L1', 'R1', 'R1'])
        self.assertEqual(listed_names(diff_table), ['L1', 'L1', 'R1', 'R1'])
        self.assertEqual(all_table[0][0], 'a.xls')
        self.assertEqual(all_table[1][0], 'b.xls')
        self.assertEqual(cells[0][1:], [3])
        self.assertEqual(cells[2][1:], [1])

    def test_unchecked_column_does_not_count_as_a_difference(self):
        columns = dict(COMPARED)
        columns['-X_CORD-'] = False
        mash1 = mash('a.xls', [component('C1'), component('L1', x=1.0), component('R1', part='OLD')])
        mash2 = mash('b.xls', [component('C1'), component('L1', x=9.0), component('R1', part='NEW')])

        all_table, diff_table, cells = MashFileService().build_compare_tables(mash1, mash2, columns)

        self.assertEqual(listed_names(diff_table), ['R1', 'R1'])
        self.assertEqual(listed_names(all_table), ['C1', 'C1', 'L1', 'L1', 'R1', 'R1'])
        l1_rows = [row for row in all_table if row and row[1] == 'L1']
        self.assertEqual([row[4] for row in l1_rows], ['no data', 'no data'])
        self.assertFalse(any(3 in group for group in cells))

    def test_component_missing_from_one_mash_is_a_difference(self):
        mash1 = mash('a.xls', [component('C1')])
        mash2 = mash('b.xls', [component('C1'), component('D2')])

        _all_table, diff_table, _cells = MashFileService().build_compare_tables(mash1, mash2, COMPARED)

        diff_rows = [row for row in diff_table if row and row[0]]
        self.assertEqual(sorted(row[1] for row in diff_rows), ['D2', 'no data'])
        self.assertTrue(any(row[1] == 'no data' and row[2] == 'no data' for row in diff_rows))

    def test_coordinates_that_round_the_same_are_not_a_difference(self):
        service = MashFileService()

        def fake_extract(location):
            x_value = 1.2344 if location == 'one' else 1.2342
            return mash(location + '.xls', [component('C1', x=x_value)])

        service.extract_mash_data = fake_extract
        all_table, diff_table, _cells = service.compare_two_mashes('one', 'two', COMPARED)

        self.assertEqual(diff_table, [])
        self.assertEqual(all_table[0][4], all_table[1][4])
        self.assertEqual(
            MashFileService.visible_compare_rows(all_table, diff_table, True),
            [],
        )
        self.assertEqual(
            MashFileService.visible_compare_rows(all_table, diff_table, False),
            all_table,
        )

    def test_first_component_difference_is_listed_and_painted_yellow(self):
        # Mash files have no title row. The first line is a component.
        rows_a = [
            ['C1', 'OLD', 'RES', 1.25, 2.5, 90, 'TOP', 'SMD', 'R', ''],
            ['R2', 'SAME', 'RES', 3, 4, 0, 'TOP', 'SMD', 'R', ''],
        ]
        rows_b = [
            ['C1', 'NEW', 'RES', 1.25, 2.5, 90, 'TOP', 'SMD', 'R', ''],
            ['R2', 'SAME', 'RES', 3, 4, 0, 'TOP', 'SMD', 'R', ''],
        ]
        with tempfile.TemporaryDirectory() as folder:
            first = self._write_mash(os.path.join(folder, 'a.xlsx'), rows_a)
            second = self._write_mash(os.path.join(folder, 'b.xlsx'), rows_b)
            all_table, diff_table, _cells = MashFileService().compare_two_mashes(first, second, COMPARED)
            self.assertEqual(listed_names(all_table), ['C1', 'C1', 'R2', 'R2'])
            self.assertEqual(listed_names(diff_table), ['C1', 'C1'])

            path = os.path.join(folder, 'mashCompareExport.xlsx')
            ExportToExcelRepository().create_store_excel(
                path, diff_table, MashCompare.mash_compare_table_headings
            )
            sheet = load_workbook(path).active

        # Part Number is the third column. Only the C1 pair is yellow there.
        self.assertTrue(self._is_yellow(sheet.cell(row=2, column=3)))
        self.assertTrue(self._is_yellow(sheet.cell(row=3, column=3)))
        self.assertFalse(self._is_yellow(sheet.cell(row=2, column=1)))
        self.assertFalse(self._is_yellow(sheet.cell(row=2, column=2)))
        self.assertEqual(sheet.cell(row=2, column=2).value, 'C1')
        self.assertEqual(sheet.cell(row=3, column=3).value, 'NEW')

    def test_column_title_row_is_not_treated_as_a_component(self):
        header = ['Name', 'Part Number', 'Description', 'X', 'Y', 'Rotation', 'Side', 'Mount', 'Type', 'Remarks']
        rows_a = [['C1', 'OLD', 'RES', 1, 2, 90, 'TOP', 'SMD', 'R', '']]
        rows_b = [['C1', 'NEW', 'RES', 1, 2, 90, 'TOP', 'SMD', 'R', '']]
        with tempfile.TemporaryDirectory() as folder:
            first = self._write_mash(os.path.join(folder, 'a.xlsx'), rows_a, header)
            second = self._write_mash(os.path.join(folder, 'b.xlsx'), rows_b, header)
            _all_table, diff_table, _cells = MashFileService().compare_two_mashes(first, second, COMPARED)
        self.assertEqual(listed_names(diff_table), ['C1', 'C1'])

    def test_full_export_highlights_only_cells_that_differ(self):
        headings = ['Mash', 'Name', 'Part Number']
        table = [
            ['a.xls', 'C1', 'AAA'],
            ['b.xls', 'C1', 'BBB'],
            ['', '', ''],
            ['a.xls', 'R1', 'SAME'],
            ['b.xls', 'R1', 'SAME'],
            ['', '', ''],
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'mashCompareExport.xlsx')
            ExportToExcelRepository().create_store_excel(path, table, headings)
            sheet = load_workbook(path).active

        self.assertTrue(self._is_yellow(sheet.cell(row=2, column=3)))
        self.assertTrue(self._is_yellow(sheet.cell(row=3, column=3)))
        self.assertFalse(self._is_yellow(sheet.cell(row=2, column=1)))
        self.assertFalse(self._is_yellow(sheet.cell(row=5, column=3)))
        self.assertFalse(self._is_yellow(sheet.cell(row=6, column=3)))

    @staticmethod
    def _write_mash(path, rows, header=None):
        workbook = Workbook()
        sheet = workbook.active
        if header:
            sheet.append(header)
        for row in rows:
            sheet.append(list(row))
        workbook.save(path)
        return path

    @staticmethod
    def _is_yellow(cell):
        color = getattr(cell.fill.fgColor, 'rgb', None)
        return color is not None and str(color).upper().endswith('FFFF00')


class MashCompareWindowTest(unittest.TestCase):
    def test_empty_difference_list_disables_export_until_all_rows_are_shown(self):
        all_table = [
            ['a.xls', 'R1', 'SAME'] + [''] * 8,
            ['b.xls', 'R1', 'SAME'] + [''] * 8,
            [''] * 10,
        ]
        view = MashCompare()
        try:
            table, cells = view._show_compare_result({'-DIFF_ONLY-': True}, all_table, [], [[1]])
            self.assertEqual(table, [])
            self.assertEqual(cells, [[1]])
            self.assertEqual(view.window['-TABLE-'].widget.get_children(), ())
            self.assertEqual(str(view.window['-EXCEL-'].widget.cget('state')), 'disabled')

            table, cells = view._show_compare_result({'-DIFF_ONLY-': False}, all_table, [], [[1]])
            self.assertEqual(table, all_table)
            self.assertIsNone(cells)
            self.assertEqual(len(view.window['-TABLE-'].widget.get_children()), 3)
            self.assertEqual(str(view.window['-EXCEL-'].widget.cget('state')), 'normal')
        finally:
            view.window.close()

    def test_checkbox_filters_the_on_screen_list(self):
        all_table = [
            ['a.xls', 'C1', 'AAA'] + [''] * 8,
            ['b.xls', 'C1', 'BBB'] + [''] * 8,
            [''] * 10,
            ['a.xls', 'R1', 'SAME'] + [''] * 8,
            ['b.xls', 'R1', 'SAME'] + [''] * 8,
            [''] * 10,
        ]
        diff_table = all_table[:3]
        captured = {}
        original = MashFileService.compare_two_mashes

        def fake_compare(self, location1, location2, columns):
            captured['files'] = (location1, location2)
            captured['part'] = columns['-PART_NUMBER-']
            return all_table, diff_table, [[1, 2], [2, 2]]

        MashFileService.compare_two_mashes = fake_compare
        view = MashCompare()
        try:
            self.assertTrue(view.window['-DIFF_ONLY-'].get())

            def row_names():
                tree = view.window['-TABLE-'].widget
                return [
                    tree.item(item, 'values')[1]
                    for item in tree.get_children()
                    if tree.item(item, 'values')[0]
                ]

            def show_all():
                captured['after_compare'] = row_names()
                captured['excel_after_compare'] = str(view.window['-EXCEL-'].widget.cget('state'))
                view.window['-DIFF_ONLY-'].widget.invoke()
                view.window.top.after(100, show_diff_again)

            def show_diff_again():
                captured['after_show_all'] = row_names()
                captured['excel_after_show_all'] = str(view.window['-EXCEL-'].widget.cget('state'))
                view.window['-DIFF_ONLY-'].widget.invoke()
                view.window.top.after(100, finish)

            def finish():
                captured['after_show_diff'] = row_names()
                view.window._emit('Cancel')

            def start():
                view.window['-FILE1-'].update(value='a.xls')
                view.window['-FILE2-'].update(value='b.xls')
                view.window._emit('-COMPARE-')
                view.window.top.after(100, show_all)

            view.window.top.after(0, start)
            view.run_window()
        finally:
            MashFileService.compare_two_mashes = original
            if not view.window._closed:
                view.window.close()

        self.assertEqual(captured['files'], ('a.xls', 'b.xls'))
        self.assertTrue(captured['part'])
        self.assertEqual(captured['after_compare'], ['C1', 'C1'])
        self.assertEqual(captured['excel_after_compare'], 'normal')
        self.assertEqual(captured['after_show_all'], ['C1', 'C1', 'R1', 'R1'])
        self.assertEqual(captured['excel_after_show_all'], 'normal')
        self.assertEqual(captured['after_show_diff'], ['C1', 'C1'])
        self.assertEqual(view.view, 'main view')


if __name__ == '__main__':
    unittest.main()
