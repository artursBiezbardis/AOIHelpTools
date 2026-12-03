import pandas as pd
from numpy import ndarray


class MashFileRepository:

    @staticmethod
    def get_mash_table(location: str) -> ndarray:

        # header=None keeps the first component. The default treats that row as
        # column names, so a difference on it never reaches the compare table.
        # calamine reads both the .xls and .xlsx mash exports.
        return pd.read_excel(location, header=None, engine='calamine').to_numpy()
