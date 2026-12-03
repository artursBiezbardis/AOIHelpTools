import os

import createWindow as ui
import app.repositories.mashFileRepository.exportMashToExcelRepository as mashToExcel
import app.services.settingsService.settingsService as exportPath


class ExportToExcelService:
    def __init__(self):
        export_folder = exportPath.SettingsService().get_setting('-MASH_COMPARE_EXPORT_PATH-')
        self.path = os.path.join(export_folder, 'mashCompareExport.xlsx')

    def create_excel(self, table_data: list, column_names: list, cells_with_differences=None):
        repository = mashToExcel.ExportToExcelRepository()
        while True:
            try:
                repository.create_store_excel(
                    self.path,
                    table_data,
                    column_names,
                    cells_with_differences,
                )
                return
            except PermissionError:
                if not os.path.isfile(self.path):
                    raise
                retry = ui.popup_ok_cancel(
                    "The mashCompare Excel file is open.\n\n"
                    "Please close it, then click Retry.\n\n"
                    f"{self.path}",
                    title="Close mashCompare Excel file",
                    ok_text="Retry",
                    cancel_text="Cancel",
                )
                if not retry:
                    return
