"""
simulation.py
- generate_synthetic_week(): crée un jeu horaire synthétique (1 semaine par défaut).
- simulate_plant(): modèle horaire de récupération, stockage, consommation résiduelle.
- estimate_exchanger_area(): calc UA->area, renvoie une estimation et profils horaires.
- optimize_area_npv(): recherche par grille (ou optimisation) pour NPV minimal.
- utility: scaling to year, sanity checks.

IMPORTANT:
- Les modèles thermiques ici sont volontairement simples pour prototype.
- Pour publication/livraison industrielle, remplacer LMTD simplifié par calcul détaillé,
  intégrer contraintes process et méthode de pincement intermittent.
"""

import numpy as np
import pandas as pd
from math import isfinite

def generate_synthetic_week(
    start='2025-01-01 00:00',
    hours=24*7,
    baseline_electric_kW=1200.0,
    vulcanization_steam_kW=600.0,
    production_baseline=200.0,
    presses_count=12,
    avg_press_power_kW=50.0,
    fraction_lost_as_heat=0.35,
    solar_peak_kW=250.0,
    work_start=7,
    work_end=19
):
    """
    Retourne DataFrame horaire avec colonnes:
    time, production_rate_tires_per_hour, electric_load_kW, press_residual_heat_kW,
    solar_wall_kW, steam_required_kW
    """
    time_index = pd.date_range(start=start, periods=hours, freq='H')
    hour_of_day = np.array([t.hour for t in time_index])
    is_working = ((hour_of_day >= work_start) & (hour_of_day < work_end)).astype(float)
    # production profile (daily sinusoidal modulation during working hours)
    production_rate = production_baseline * (1 + 0.15 * np.sin(2 * np.pi * (np.arange(hours) / 24))) * is_working
    electric_load_kW = baseline_electric_kW + 150.0 * is_working * (1 + 0.05 * np.sin(2 * np.pi * (np.arange(hours) / 24)))
    press_power_total_kW = presses_count * avg_press_power_kW * is_working
    press_residual_heat_kW = press_power_total_kW * fraction_lost_as_heat
    solar_profile = np.maximum(0, solar_peak_kW * np.sin(np.pi * (hour_of_day - 6) / 12))
    steam_required_kW = vulcanization_steam_kW * (production_rate / production_baseline + 0.05)
    df = pd.DataFrame({
        'time': time_index,
        'production_rate_tires_per_hour': production_rate,
        'electric_load_kW': electric_load_kW,
        'press_residual_heat_kW': press_residual_heat_kW,
        'solar_wall_kW': solar_profile,
        'steam_required_kW': steam_required_kW
    })
    return df

def simulate_plant(df,
                   storage_capacity_kWh=2000.0,
                   storage_efficiency=0.9,
                   storage_loss_fraction_per_hour=0.001):
    """
    Simule l'utilisation directe, le stockage et la décharge sur une série horaire.
    Renvoie DataFrame enrichi et vecteurs de performance.
    - df must contain columns: time, press_residual_heat_kW, solar_wall_kW, steam_required_kW
    """
    hours = len(df)
    soc = np.zeros(hours)
    soc[0] = storage_capacity_kWh * 0.2
    direct_recovered_kW = np.zeros(hours)
    to_storage_kW = np.zeros(hours)
    storage_discharge_kW = np.zeros(hours)
    net_gas_consumption_kW = np.zeros(hours)

    for t in range(hours):
        available_heat = float(df.at[t, 'press_residual_heat_kW']) + float(df.at[t, 'solar_wall_kW'])
        steam_need = float(df.at[t, 'steam_required_kW'])
        # Use available heat directly first
        direct_used = min(available_heat, steam_need)
        direct_recovered_kW[t] = direct_used
        remaining = max(0.0, available_heat - direct_used)
        # Charge storage
        capacity_left = max(0.0, storage_capacity_kWh - soc[t])
        charge_kW = min(remaining, capacity_left)
        to_storage_kW[t] = charge_kW
        sc = soc[t] + charge_kW * storage_efficiency
        # self-loss
        sc = max(0.0, sc * (1 - storage_loss_fraction_per_hour))
        # discharge if deficit
        deficit = steam_need - direct_used
        if deficit > 0 and sc > 0:
            discharge = min(deficit, sc)
            storage_discharge_kW[t] = discharge
            sc = sc - discharge
            deficit -= discharge
        net_gas_consumption_kW[t] = max(0.0, deficit)
        soc[t] = sc
        if t < hours - 1:
            soc[t+1] = soc[t]

    df_out = df.copy().reset_index(drop=True)
    df_out['direct_recovered_kW'] = direct_recovered_kW
    df_out['to_storage_kW'] = to_storage_kW
    df_out['storage_discharge_kW'] = storage_discharge_kW
    df_out['storage_soc_kWh'] = soc
    df_out['net_gas_consumption_kW'] = net_gas_consumption_kW
    return df_out

def estimate_exchanger_area(df, overall_U_W_per_m2K=80.0, min_deltaT_k=10.0):
    """
    Estimation simplifiée: pour la chaleur utilisée directement, calcule UA ≈ Q / dT,
    area = UA / U. Renvoie profil horaire d'aire requise et q_total.
    Note: c'est une approximation pédagogique (ne remplace pas le calcul LMTD détaillé).
    """
    Q_W = df['direct_recovered_kW'] * 1000.0  # kW -> W
    UA_needed = Q_W / max(min_deltaT_k, 0.1)
    area_m2 = UA_needed / overall_U_W_per_m2K
    area_m2 = area_m2.replace([np.inf, -np.inf], 0).fillna(0)
    suggested_area_95 = float(np.percentile(area_m2, 95))
    return area_m2, suggested_area_95

def optimize_area_npv(df, area_grid=None,
                      cost_per_m2=2000.0, gas_price_per_kWh=0.03,
                      electricity_price_per_kWh=0.12,
                      discount_rate=0.07, analysis_years=10):
    """
    Recherche simple sur grille d'aire pour minimiser la NPV (CAPEX - économies actualisées).
    - annual_savings approximés par l'énergie récupérée (direct + stockage usage) * prix gaz.
    """
    if area_grid is None:
        # auto grid based on data
        _, suggested = estimate_exchanger_area(df)
        area_grid = np.linspace(max(1.0, suggested*0.1), suggested*5 + 1.0, 120)

    # compute annual recovered energy (scale weekly sample to annual by ratio)
    hours_sample = len(df)
    recovered_kWh_sample = (df['direct_recovered_kW'] + df['storage_discharge_kW']).sum()
    annual_equivalent_kWh = recovered_kWh_sample * (8760.0 / hours_sample)

    npv_list = []
    for area in area_grid:
        capex = area * cost_per_m2
        annual_savings = annual_equivalent_kWh * gas_price_per_kWh
        discount_factors = sum([1.0 / ((1.0 + discount_rate) ** y) for y in range(1, analysis_years+1)])
        npv = capex - annual_savings * discount_factors
        npv_list.append(npv)
    npv_arr = np.array(npv_list)
    best_idx = int(np.argmin(npv_arr))
    return area_grid, npv_arr, area_grid[best_idx], float(npv_arr[best_idx]), annual_equivalent_kWh

# Utility: sanity check of df (columns)
def sanity_check_df(df):
    required = ['time', 'press_residual_heat_kW', 'solar_wall_kW', 'steam_required_kW']
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise KeyError(f"Colonnes manquantes: {missing}")
    return True
