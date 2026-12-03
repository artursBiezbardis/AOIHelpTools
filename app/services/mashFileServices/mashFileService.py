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
            if not isinstance(item[0], (int, float, complex)):
                component_name = item[0].strip()
                if self.is_valid_component_name(component_name):
                    item = np.array(item)
                    item = item.tolist()
                    item = self.format_data_content(item)
                    mash_data[component_name] = item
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

            if not self.rows_equal(mash_data1[component], mash_data2[component]):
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
    def rows_equal(row1, row2):
        if len(row1) != len(row2):
            return False
        return all(MashFileService.values_equal(left, right) for left, right in zip(row1, row2))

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
        left = MashFileService.normalize_cell(left)
        right = MashFileService.normalize_cell(right)
        return left == right

    @staticmethod
    def normalize_cell(value):
        if value is None:
            return ''
        if isinstance(value, float) and np.isnan(value):
            return ''
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        text = str(value).strip()
        if text.lower() in ('', 'nan', 'none'):
            return ''
        return value

    @staticmethod
    def format_data_content(item):
        component = item
        for key, value in enumerate(component):
            if key >= 10:
                del component[key]
            else:
                if isinstance(value, float) and np.isnan(value):
                    component[key] = ''
                elif not isinstance(value, (int, float)):
                    str_value = str(value).strip().replace(",", ".")

                    if str_value.lower() in ('', 'nan', 'none'):
                        str_value = ''
                    elif not helper.Helpers().is_number(str_value):
                        str_value = str_value.upper()
                        str_value = helper.Helpers().replace_special_letters(str_value)
                    else:
                        str_value = float(str_value)

                    component[key] = str_value
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    component[key] = float(value)

        return component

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
