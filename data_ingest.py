"""
data_ingest.py
Fonctions pour ingérer données réelles et récupérer fichiers publics.
- load_csv: charger CSV horaire (format attendu ci-dessous).
- load_excel: charger feuille Excel.
- download_file: téléchargement simple d'URL vers fichier local.
- simple_scrape_for_pdfs: exemple de récupération de PDF listés sur une page (respecter robots.txt).
- NOTES:
    - Respectez les conditions d'utilisation des sites et robots.txt.
    - Pour extraction complexe depuis PDF (tables), utilisez tabula-py ou camelot (requiert Java/Ghostscript).
"""

import os
import requests
import pandas as pd
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def load_csv(path, time_col='time', parse_dates=True):
    """
    Charge un CSV et vérifie colonnes essentielles. Retourne DataFrame.
    Colonnes recommandées (horaire) :
    - time (datetime)
    - electric_load_kW
    - press_power_kW (ou press_residual_heat_kW)
    - press_residual_heat_kW
    - steam_required_kW
    - solar_wall_kW
    - production_rate (optional)
    - gas_consumption_kW (optional)
    """
    df = pd.read_csv(path)
    if parse_dates:
        if time_col in df.columns:
            df[time_col] = pd.to_datetime(df[time_col])
            df = df.sort_values(time_col).reset_index(drop=True)
        else:
            raise KeyError(f"Colonne temporelle '{time_col}' introuvable dans le fichier.")
    return df

def load_excel(path, sheet_name=0, time_col='time', parse_dates=True):
    df = pd.read_excel(path, sheet_name=sheet_name)
    if parse_dates and time_col in df.columns:
        df[time_col] = pd.to_datetime(df[time_col])
    return df

def download_file(url, dest_folder='downloads', filename=None, timeout=60):
    os.makedirs(dest_folder, exist_ok=True)
    if filename is None:
        filename = url.split('/')[-1].split('?')[0] or 'downloaded_file'
    dest = os.path.join(dest_folder, filename)
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    with open(dest, 'wb') as f:
        f.write(r.content)
    return dest

def simple_scrape_for_pdfs(page_url, dest_folder='downloads', max_files=5):
    """
    Exemple de scraping simple : télécharge les liens PDF trouvés sur la page.
    ATTENTION: respecter robots.txt; n'utiliser que sur sites autorisés.
    """
    os.makedirs(dest_folder, exist_ok=True)
    r = requests.get(page_url, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')
    links = soup.find_all('a', href=True)
    pdf_urls = []
    for a in links:
        href = a['href']
        if href.lower().endswith('.pdf'):
            pdf_urls.append(urljoin(page_url, href))
    downloaded = []
    for i, url in enumerate(pdf_urls[:max_files]):
        fname = url.split('/')[-1]
        path = download_file(url, dest_folder=dest_folder, filename=fname)
        downloaded.append(path)
    return downloaded

# Example usage (commented):
# df = load_csv('demo_tire_plant_week.csv')
# pdfs = simple_scrape_for_pdfs('https://example.com/reports', max_files=3)
