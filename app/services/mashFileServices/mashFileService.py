import app.repositories.mashFileRepository.mashFileRepository as mashFileRepo
import re
import helpers.helpers as helper
import numpy as np
from decimal import Decimal, ROUND_HALF_UP


class MashFileService:

    def extract_mash_data(self, location):

        mash_table = mashFileRepo.MashFileRepository().get_mash_table(location)
        component_names = []
        mash_data = {}
        file_name = helper.Helpers().get_filename_from_path(location)
        for item in mash_table:
            component_name = self.component_name_from_cell(item[0] if len(item) else None)
            if component_name and self.is_valid_component_name(component_name):
                row = self.format_data_content(list(item))
                mash_data[component_name] = row
                component_names.append(component_name)
        results = [file_name, component_names, mash_data]

        return results

    def compare_two_mashes(self, location1, location2, mash_values_not_compared):

        mash1 = self.extract_mash_data(location1)
        mash2 = self.extract_mash_data(location2)
        self.round_coordinates(mash1[2])
        self.round_coordinates(mash2[2])
        return self.build_compare_tables(mash1, mash2, mash_values_not_compared)

    def build_compare_tables(self, mash1, mash2, mash_values_not_compared):

        empty_row = ['', '', '', '', '', '', '', '', '', '']
        all_table = []
        diff_table = []
        file_name1 = mash1[0]
        file_name2 = mash2[0]
        comp_name_list1 = mash1[1]
        comp_name_list2 = mash2[1]
        mash_data1 = mash1[2]
        mash_data2 = mash2[2]
        comp_list = self.get_list_of_components_from_mashes(comp_name_list1, comp_name_list2)
        row_count = 0
        cells_with_differences = []
        mash_columns_not_to_compare = self.convert_to_list_mash_columns_not_to_compare(mash_values_not_compared)

        for component in comp_list:
            no_data = ['no data', 'no data', 'no data', 'no data', 'no data', 'no data', 'no data', 'no data',
                       'no data', 'no data']
            if component not in mash_data1:
                mash_data1[component] = list(no_data)
            if component not in mash_data2:
                mash_data2[component] = list(no_data)

            mash_data1[component] = self.update_cell_to_ignore(mash_data1[component],
                                                               mash_columns_not_to_compare)
            mash_data2[component] = self.update_cell_to_ignore(mash_data2[component],
                                                               mash_columns_not_to_compare)
            data_row1 = [file_name1] + list(mash_data1[component])
            data_row2 = [file_name2] + list(mash_data2[component])
            all_table.append(data_row1)
            all_table.append(data_row2)
            all_table.append(list(empty_row))

            # Same rule as the Excel export: a row is listed when at least one
            # cell other than the mash file name would be painted yellow.
            if self.display_pair_has_difference(data_row1, data_row2):
                row_count += 1
                # Column indexes are on the mash row, before the file name is prepended.
                data_row_diff_location = self.locate_diff_in_row(
                    row_count, mash_data1[component], mash_data2[component]
                )
                cells_with_differences.append(data_row_diff_location[0])
                cells_with_differences.append(data_row_diff_location[1])
                diff_table.append(data_row1)
                diff_table.append(data_row2)
                diff_table.append(list(empty_row))
                row_count += 2

        return [all_table, diff_table, cells_with_differences]

    @staticmethod
    def visible_compare_rows(all_table, diff_table, differences_only):
        if differences_only:
            return diff_table
        return all_table

    @staticmethod
    def display_pair_has_difference(row1, row2):
        # Column 0 is the mash file name. It always differs and is never yellow.
        return not MashFileService.rows_equal(row1[1:], row2[1:])

    @staticmethod
    def rows_equal(row1, row2):
        width = min(len(row1), len(row2))
        for index in range(width):
            if not MashFileService.values_equal(row1[index], row2[index]):
                return False
        extras = list(row1[width:]) + list(row2[width:])
        return all(MashFileService.values_equal(cell, '') for cell in extras)

    @staticmethod
    def component_name_from_cell(value):
        if isinstance(value, bool) or isinstance(value, (int, float, complex)):
            return ''
        if not isinstance(value, str):
            return ''
        return value.strip()

    @staticmethod
    def get_list_of_components_from_mashes(comp_name_list1, comp_name_list2):

        comp_name_list1.extend(comp_name_list2)
        comp_name_list = list(set(comp_name_list1))
        comp_name_list.sort()
        return comp_name_list

    @staticmethod
    def is_valid_component_name(name):
        try:
            return re.fullmatch(r'[a-zA-Z]+\d{1,7}', name) is not None
        except TypeError:
            return False

    @staticmethod
    def locate_diff_in_row(row, mash_data1, mash_data2):

        diff1 = []
        diff2 = []
        diff1.append(row)
        for i, (item1, item2) in enumerate(zip(mash_data1, mash_data2)):
            if not MashFileService.values_equal(item1, item2):
                diff1.append(i)

        for item in diff1:
            diff2.append(item)
        diff2[0] = row + 1

        return [diff1, diff2]

    @staticmethod
    def values_equal(left, right):
        return MashFileService.normalize_cell(left) == MashFileService.normalize_cell(right)

    @staticmethod
    def normalize_cell(value):
        # Same normalization the Excel export uses before it paints a cell yellow.
        if value is None:
            return ''
        if isinstance(value, float) and np.isnan(value):
            return ''
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip()
        if text.lower() in ('', 'nan', 'none'):
            return ''
        try:
            return float(text.replace(',', '.'))
        except ValueError:
            return text.upper()

    @staticmethod
    def format_data_content(item):
        component = list(item[:10])
        if len(component) < 10:
            component.extend([''] * (10 - len(component)))
        for key, value in enumerate(component):
            component[key] = MashFileService._format_cell(value)
        return component

    @staticmethod
    def _format_cell(value):
        if isinstance(value, float) and np.isnan(value):
            return ''
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return float(value)
        str_value = str(value).strip().replace(',', '.')
        if str_value.lower() in ('', 'nan', 'none'):
            return ''
        if helper.Helpers().is_number(str_value):
            return float(str_value)
        str_value = str_value.upper()
        return helper.Helpers().replace_special_letters(str_value)

    @staticmethod
    def round_coordinates(mash_data):
        for row in mash_data.values():
            for index in (3, 4):
                if index < len(row):
                    row[index] = MashFileService.round_coordinate(row[index])

    @staticmethod
    def round_coordinate(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value
        if isinstance(value, float) and np.isnan(value):
            return value
        rounded = Decimal(str(float(value))).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
        return float(rounded)

    @staticmethod
    def convert_to_list_mash_columns_not_to_compare(mash_values_not_compared):
        list_value = {
            '-PART_NUMBER-': 1,
            '-DESCRIPTION-': 2,
            '-X_CORD-': 3,
            '-Y_CORD-': 4,
            '-ROTATION-': 5,
            '-SIDE-': 6
        }
        updated_list = []

        for key, value in mash_values_not_compared.items():
            if not value:
                updated_list.append(list_value[key])

        return updated_list

    @staticmethod
    def update_cell_to_ignore(mash_data, mash_columns_not_to_compare):
        formatted_mash_row = mash_data
        for value in mash_columns_not_to_compare:
            formatted_mash_row[value] = 'no data'

        return formatted_mash_row
