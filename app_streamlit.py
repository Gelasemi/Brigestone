"""
app_streamlit.py
Interface Streamlit pour:
- charger données ou générer synthétique
- configurer paramètres (presses, stockage, coûts)
- lancer simulation et optimisation
- visualiser graphiques et télécharger résultats
"""

import streamlit as st
import pandas as pd
import numpy as np
import io
import matplotlib.pyplot as plt
from simulation import generate_synthetic_week, simulate_plant, estimate_exchanger_area, optimize_area_npv
from data_ingest import load_csv, load_excel

st.set_page_config(page_title="Retrofit Heat Recovery - Prototype", layout="wide")

st.title("Prototype - Rétrofit : récupération de chaleur résiduelle (usine pneu)")

# Sidebar: données input
st.sidebar.header("1. Données d'entrée")
option = st.sidebar.radio("Source des données", ("Générer données synthétiques", "Uploader CSV/Excel"))

if option == "Uploader CSV/Excel":
    uploaded = st.sidebar.file_uploader("Téléverser un CSV horaire ou Excel", type=['csv','xlsx'])
    if uploaded is not None:
        try:
            if uploaded.type == 'text/csv' or uploaded.name.endswith('.csv'):
                df = pd.read_csv(uploaded)
                if 'time' in df.columns:
                    df['time'] = pd.to_datetime(df['time'])
                st.success("CSV chargé avec succès")
            else:
                df = pd.read_excel(uploaded)
                if 'time' in df.columns:
                    df['time'] = pd.to_datetime(df['time'])
                st.success("Excel chargé avec succès")
        except Exception as e:
            st.error(f"Erreur lecture fichier: {e}")
            df = None
    else:
        df = None
else:
    df = None

st.sidebar.header("2. Paramètres de génération (si synthétique)")
baseline_electric_kW = st.sidebar.number_input("Baseline electric load (kW)", value=1200.0)
vulcanization_steam_kW = st.sidebar.number_input("Vulcanization steam baseline (kW)", value=600.0)
production_baseline = st.sidebar.number_input("Production baseline (tires/day)", value=200.0)
presses_count = st.sidebar.number_input("Nombre de presses", value=12)
avg_press_power_kW = st.sidebar.number_input("Puissance moyenne d'une press (kW)", value=50.0)
fraction_lost_as_heat = st.sidebar.number_input("Fraction convertie en chaleur récupérable", value=0.35, min_value=0.0, max_value=1.0)
solar_peak_kW = st.sidebar.number_input("Puissance pic mur solaire (kW)", value=250.0)
hours = st.sidebar.number_input("Durée simulation (heures)", value=24*7, step=24)

st.sidebar.header("3. Paramètres stockage & échangeurs")
storage_capacity_kWh = st.sidebar.number_input("Capacité stockage thermique (kWh)", value=2000.0)
storage_efficiency = st.sidebar.number_input("Rendement stockage (0-1)", value=0.9, min_value=0.1, max_value=1.0)
overall_U = st.sidebar.number_input("U global échangeur (W/m².K)", value=80.0)
min_deltaT = st.sidebar.number_input("ΔT minimum (°C) pour échangeur", value=10.0)

st.sidebar.header("4. Paramètres économiques")
cost_per_m2 = st.sidebar.number_input("Coût CAPEX par m² échangeur (USD/m²)", value=2000.0)
gas_price = st.sidebar.number_input("Prix gaz (USD/kWh)", value=0.03)
electricity_price = st.sidebar.number_input("Prix électricité (USD/kWh)", value=0.12)
discount_rate = st.sidebar.number_input("Taux d'actualisation", value=0.07)
analysis_years = st.sidebar.number_input("Horizon d'analyse (années)", value=10)

# Run simulation button
if st.button("Lancer simulation"):
    if df is None:
        # generate synthetic
        st.info("Génération de données synthétiques...")
        df = generate_synthetic_week(
            start='2025-01-01 00:00',
            hours=int(hours),
            baseline_electric_kW=float(baseline_electric_kW),
            vulcanization_steam_kW=float(vulcanization_steam_kW),
            production_baseline=float(production_baseline),
            presses_count=int(presses_count),
            avg_press_power_kW=float(avg_press_power_kW),
            fraction_lost_as_heat=float(fraction_lost_as_heat),
            solar_peak_kW=float(solar_peak_kW)
        )

    # basic checks
    required_cols = ['time', 'press_residual_heat_kW', 'solar_wall_kW', 'steam_required_kW']
    if not all(c in df.columns for c in required_cols):
        st.warning("Le tableau d'entrée ne contient pas toutes les colonnes nécessaires. Génération de colonnes manquantes en utilisant hypothèses.")
        # attempt to fill missing columns if possible:
        if 'press_residual_heat_kW' not in df.columns:
            df['press_residual_heat_kW'] = int(presses_count) * float(avg_press_power_kW) * float(fraction_lost_as_heat) * ((df.get('time', pd.date_range('2025-01-01', periods=len(df), freq='H')).dt.hour >= 7) & (df.get('time', pd.date_range('2025-01-01', periods=len(df), freq='H')).dt.hour < 19)).astype(float)
        if 'solar_wall_kW' not in df.columns:
            hour_of_day = df['time'].dt.hour if 'time' in df.columns else pd.Series(np.tile(np.arange(24), int(np.ceil(len(df)/24)))[:len(df)])
            df['solar_wall_kW'] = np.maximum(0, float(solar_peak_kW) * np.sin(np.pi * (hour_of_day - 6) / 12))
        if 'steam_required_kW' not in df.columns:
            df['steam_required_kW'] = float(vulcanization_steam_kW) * (df.get('production_rate_tires_per_hour', 0) / max(1.0, float(production_baseline)) + 0.05)

    # run simulation
    st.info("Simulation en cours...")
    df_sim = simulate_plant(df,
                            storage_capacity_kWh=float(storage_capacity_kWh),
                            storage_efficiency=float(storage_efficiency))

    # estimate area and optimize
    st.info("Estimation échangeur et optimisation thermo-éco...")
    area_profile, suggested_area = estimate_exchanger_area(df_sim, overall_U_W_per_m2K=float(overall_U), min_deltaT_k=float(min_deltaT))
    area_grid, npv_arr, best_area, best_npv, annual_eq_kWh = optimize_area_npv(
        df_sim,
        area_grid=None,
        cost_per_m2=float(cost_per_m2),
        gas_price_per_kWh=float(gas_price),
        electricity_price_per_kWh=float(electricity_price),
        discount_rate=float(discount_rate),
        analysis_years=int(analysis_years)
    )

    # show tables and statistics
    st.subheader("Résumé (estimations rapides)")
    st.write(f"Énergie récupérée (échantillon) direct + stockage (kWh): {round((df_sim['direct_recovered_kW'] + df_sim['storage_discharge_kW']).sum(),2)}")
    st.write(f"Equivalent annuel récupéré (kWh/an, projection): {round(annual_eq_kWh,2)}")
    st.write(f"Surface indicative (95ème percentile) m²: {round(suggested_area,2)}")
    st.write(f"Surface optimale (grid search) m²: {round(best_area,2)}")
    st.write(f"NPV optimal (USD): {round(best_npv,2)}")

    # plots: one per figure (matplotlib)
    st.subheader("Graphiques horaires")
    fig1, ax1 = plt.subplots(figsize=(10,3))
    ax1.plot(df_sim['time'], df_sim['electric_load_kW'])
    ax1.set_title('Electric Load (kW)')
    ax1.set_xlabel('Time'); ax1.set_ylabel('kW')
    st.pyplot(fig1)

    fig2, ax2 = plt.subplots(figsize=(10,3))
    ax2.plot(df_sim['time'], df_sim['press_residual_heat_kW'])
    ax2.set_title('Residual heat from presses (kW)')
    ax2.set_xlabel('Time'); ax2.set_ylabel('kW')
    st.pyplot(fig2)

    fig3, ax3 = plt.subplots(figsize=(10,3))
    ax3.plot(df_sim['time'], df_sim['solar_wall_kW'])
    ax3.set_title('Solar wall output (kW)')
    ax3.set_xlabel('Time'); ax3.set_ylabel('kW')
    st.pyplot(fig3)

    fig4, ax4 = plt.subplots(figsize=(10,3))
    ax4.plot(df_sim['time'], df_sim['steam_required_kW'], label='Steam demand (kW)')
    ax4.plot(df_sim['time'], df_sim['direct_recovered_kW'], label='Direct recovered (kW)')
    ax4.plot(df_sim['time'], df_sim['storage_discharge_kW'], label='Storage discharge (kW)')
    ax4.legend()
    ax4.set_title('Steam demand and recovered heat (kW)')
    ax4.set_xlabel('Time'); ax4.set_ylabel('kW')
    st.pyplot(fig4)

    # NPV vs area
    st.subheader("NPV vs Heat-exchanger area")
    fig5, ax5 = plt.subplots(figsize=(8,3))
    ax5.plot(area_grid, npv_arr)
    ax5.scatter([best_area], [best_npv])
    ax5.set_xlabel('Area (m²)'); ax5.set_ylabel('NPV (USD)')
    ax5.set_title('NPV vs Area')
    st.pyplot(fig5)

    # Dataframe & download
    st.subheader("Données simulées")
    st.dataframe(df_sim.head(200))
    csv = df_sim.to_csv(index=False).encode('utf-8')
    st.download_button("Télécharger résultats (CSV)", csv, file_name='simulation_results.csv', mime='text/csv')

    # mini-report
    st.subheader("Rapport sommaire")
    report = {
        'annual_recovered_kWh': annual_eq_kWh,
        'suggested_area_m2_95perc': suggested_area,
        'optimal_area_m2': best_area,
        'optimal_npv_usd': best_npv
    }
    st.json(report)

    st.success("Simulation terminée.")
else:
    st.info("Chargez des données ou générez des données synthétiques puis cliquez sur 'Lancer simulation'.")

# Footer / aide
st.markdown("""
**Notes importantes :**
- Ce prototype est pédagogique. Pour un livrable industriel, intégrez la méthode de *pinch analysis intermittent* (référence Sorin, Université de Sherbrooke) pour le ciblage précis, incluez bilans détaillés LMTD et contraintes process.
- Respectez la confidentialité et les règles d'accès aux données usine.  
""")
