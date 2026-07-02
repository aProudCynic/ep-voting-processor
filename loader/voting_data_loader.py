from typing import Optional
from const import CURRENT_TERM
from os import makedirs
from os.path import exists
import requests

from scraper import scrape

def cache_voting_data(date_to_examine, logger, offline=False) -> Optional[str]:
    foldername = "xml"
    filename = f"{foldername}/{date_to_examine}.xml"
    if exists(filename):
        return filename
    elif not offline:
        if not exists(foldername):
            makedirs(foldername)
        scrape(f"https://www.europarl.europa.eu/doceo/document/PV-{CURRENT_TERM}-{date_to_examine}-RCV_EN.xml")                
    else:
        logger.debug(f'file for {date_to_examine} is missing, skipping due to offline mode')
