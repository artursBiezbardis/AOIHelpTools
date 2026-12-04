import utilities.recipeProcessUtilities as recipeProcess
import app.repositories.compareRecipeMashRepository.updateBoardComponentsFromMashRepository as updateBoard
import app.repositories.compareRecipeMashRepository.setUpdatedPartsToSharedRepository as updatePanel
import app.repositories.compareRecipeMashRepository.addMissingComponentsRepository as addMissing
import app.repositories.mashFileRepository.mashFileRepository as mashFileRepo
import app.services.compareRecipeMashServices.componentAddRules as rules
import utilities.backUpUtilities as recipeBackUp
import os
import helpers.helpers as helper


class UpdateRecipeComponentsFromMash:

    def main(self, table: list, recipe_path: str, actions: dict, mash_path: str = None):

        recipe_process = recipeProcess.RecipeProcessUtilities()
        helpers = helper.Helpers()
        recipe_gzip_files = recipe_process.prepare_tmp_recipe_data(recipe_path)
        update_dictionary = self.get_components_for_update(table[0])
        self.update_recipe_boards(recipe_gzip_files, update_dictionary, table[1], actions)
        summary = ''
        added_parts = []
        if actions.get('ADD_COMPONENTS'):
            try:
                summary, added_parts = self.add_missing_components(
                    recipe_gzip_files['gzip_extract_path'], table, recipe_path, mash_path
                )
            except Exception as error:
                summary = (
                    f'Could not add components: {error}\n'
                    'Part name updates and removals were still applied.'
                )
        parts_list = self.get_part_list(update_dictionary)
        for part in added_parts:
            if part not in parts_list:
                parts_list.append(part)
        updatePanel.SetUpdatedPartsToSharedRepository().main(parts_list, recipe_gzip_files['gzip_extract_path']+'/Panel')
        backup_dir = os.path.dirname(recipe_path)+'/backupRecipes'
        recipeBackUp.BackUpUtilities.create_backup_for_file(backup_dir, recipe_path, 'recipe_before_update_from_mash_')
        list_of_gzip_files = helpers.get_files_in_folder(recipe_gzip_files['gzip_extract_path'])
        recipe_process.create_recipe_from_tmp(recipe_path, list_of_gzip_files)
        return summary

    @staticmethod
    def validate_table_for_update(table=None):
        for component in table or []:
            if rules.is_banner_row(component):
                continue
            if len(component) > 1 and component[1] != 'empty':
                return True
            if rules.is_addable_row(component):
                return True
        return False

    @staticmethod
    def get_components_for_update(table: list) -> object:
        components_to_update: object = {}
        for item in table:
            if rules.is_banner_row(item) or len(item) < 3:
                continue
            if item[1] != 'empty' and item[2] != 'empty':
                components_to_update[item[0]] = item[2]
            elif item[1] != 'empty' and item[2] == 'empty':
                components_to_update[item[0]] = 'remove'
        return components_to_update

    def add_missing_components(self, extract_path, table, recipe_path, mash_path):
        rows = table[0] if table else []
        mash_data = {}
        if table and len(table) > 1 and isinstance(table[1], dict):
            mash_data = table[1].get('mash_data') or {}
        lines = []
        refs = []
        seen = set()
        for row in rows:
            if not rules.is_missing_from_recipe(row) or row[0] in seen:
                continue
            seen.add(row[0])
            if rules.is_addable_row(row):
                refs.append(row[0])
            else:
                mount = row[3] if len(row) > 3 else ''
                kind = row[4] if len(row) > 4 else ''
                lines.append(f'Skipped {row[0]}: {rules.skip_reason(row[0], mount, kind)}')
        if not refs:
            if not lines:
                lines.append('No components to add.')
            return '\n'.join(lines), []
        fiducials, fiducial_error = self.read_mash_fiducials(mash_path, recipe_path)
        if fiducial_error:
            lines.append(fiducial_error)
        result = addMissing.AddMissingComponentsRepository().add(extract_path, mash_data, fiducials, refs)
        lines.extend(result['lines'])
        return '\n'.join(lines), result['part_numbers']

    @staticmethod
    def read_mash_fiducials(mash_path, recipe_path):
        if not mash_path or not os.path.isfile(mash_path):
            return {}, ''
        side = _board_side(recipe_path)
        try:
            table = mashFileRepo.MashFileRepository().get_mash_table(mash_path)
        except Exception as error:
            return {}, f'Could not read mash fiducials ({error}).'
        fiducials = {}
        for row in table:
            cells = list(row)
            name = _cell_text(cells[0] if cells else '')
            kind = _cell_text(cells[8] if len(cells) > 8 else '')
            if not rules.is_fiducial(name, kind):
                continue
            row_side = _cell_text(cells[6] if len(cells) > 6 else '').lower()
            if side in ('top', 'bot') and row_side and side not in row_side:
                continue
            try:
                point = (float(str(cells[3]).replace(',', '.')), float(str(cells[4]).replace(',', '.')))
            except (TypeError, ValueError, IndexError):
                continue
            label = name or f'FID{len(fiducials) + 1}'
            fiducials[label] = point
        return fiducials, ''

    @staticmethod
    def update_recipe_boards(recipe_gzip_files, update_dictionary, mash_data, actions):
        boards_list_gzip = recipe_gzip_files['gzip_list']
        boards_list_gzip.remove('Panel')
        for board_file in boards_list_gzip:
            board_path = recipe_gzip_files['gzip_extract_path']+'/'+board_file
            updateBoard.UpdateRecipeBoardComponentsFromMashRepository()\
                .update_board_components(board_path, update_dictionary, mash_data, actions)

    def set_parts_to_shared(self, update_dictionary):
        part_list = self.get_part_list(update_dictionary)

        return part_list

    @staticmethod
    def get_part_list(update_dictionary):
        part_list = []
        for key, val in update_dictionary.items():
            if val not in part_list:
                part_list.append(val)

        return part_list


def _board_side(recipe_path):
    recipe_name = os.path.basename(recipe_path or '').lower()
    for side in ('bot', 'top'):
        if side in recipe_name:
            return side
    return 'no_side'


def _cell_text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value != value:
        return ''
    return str(value).strip()
