import streamlit as st
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import wntr
import tempfile
import os

st.set_page_config(
    page_title="EPANET Hydraulic & Risk Assessment Suite",
    page_icon="💧",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# تخصيص واجهة المستخدم، إخفاء الشريط الجانبي وأدوات المنصة بالكامل
st.markdown("""
<style>
    /* إخفاء الشريط الجانبي تماماً من الوجود */
    [data-testid="stSidebar"] {
        display: none !important;
    }
    
    /* إخفاء زر إظهار الشريط الجانبي العلوي */
    [data-testid="collapsedControl"] {
        display: none !important;
    }

    /* إخفاء شريط أدوات ستريامليت العلوي وزر Manage app بالكامل */
    #MainMenu {visibility: hidden;}
    header {visibility: hidden;}
    footer {visibility: hidden;}
    .stAppToolbar {display: none !important;}
    [data-testid="stDecoration"] {display: none !important;}
    [data-testid="stStatusWidget"] {display: none !important;}
    [data-testid="stAppDeployButton"] {display: none !important;}
    .stAppDeployButton {display: none !important;}

    /* خلفية عامة بتدرجات مائية هادئة وفخمة */
    .main {
        background: linear-gradient(135deg, #F0F9FF 0%, #E0F2FE 100%);
        font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }
    
    .main-title {
        color: #0369A1;
        font-weight: 800;
        text-align: center;
        margin-bottom: 5px;
    }
    
    .sub-title {
        color: #0284C7;
        text-align: center;
        font-size: 1.15rem;
        margin-bottom: 25px;
        font-weight: 500;
    }

    [data-testid="stMetricValue"] {
        color: #0284C7 !important;
        font-weight: 700;
    }
    
    .stButton > button {
        background: linear-gradient(90deg, #0284C7 0%, #0369A1 100%);
        color: white;
        border-radius: 8px;
        font-weight: 600;
        border: none;
        box-shadow: 0 4px 6px -1px rgba(2, 132, 199, 0.3);
    }
    
    table, th, td {
        color: #0F172A !important;
    }
</style>
""", unsafe_allow_html=True)

st.markdown("<h1 class='main-title'>💧 EPANET Hydraulic & Risk Assessment Suite</h1>", unsafe_allow_html=True)
st.markdown("<p class='sub-title'>Single & Multiple Pipe Isolation | Pressure-adjusted Serviceability</p>", unsafe_allow_html=True)

import hashlib
from decimal import Decimal, ROUND_HALF_UP


def risk_index(ratio):
    # Classify the same one-decimal percentage that is displayed.
    r = float(Decimal(str(ratio)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))
    return 5 if r <= 50 else 4 if r <= 60 else 3 if r <= 70 else 2 if r <= 80 else 1


def service_fraction(pressure, p_min):
    return np.sqrt(np.clip(np.asarray(pressure, dtype=float) / p_min, 0, 1))


def run_model(model, folder, label):
    # Reference method: DDA pressures followed by pressure-based post-processing.
    model.options.hydraulic.demand_model = 'DDA'
    return wntr.sim.EpanetSimulator(model).run_sim(
        file_prefix=os.path.join(folder, label), version=2.2, convergence_error=True)


def vector(frame, time, names):
    v = frame.loc[time, names].astype(float)
    if not np.isfinite(v.to_numpy()).all():
        raise ValueError('Non-finite hydraulic results.')
    return v


def expected_demand(model, time, names):
    # WNTR stores all flow values in m³/s, regardless of INP units.
    offset = model.options.time.pattern_start
    multiplier = model.options.hydraulic.demand_multiplier
    return pd.Series({n: 1000 * model.get_node(n).demand_timeseries_list.at(
        time + offset, multiplier=multiplier) for n in names}, dtype=float)


def assess_outage(path, folder, label, closed_pipes, time, names, q0, p0, p_min):
    """Simulate one fresh model with every selected pipe closed together."""
    if not closed_pipes or len(set(closed_pipes)) != len(closed_pipes):
        raise ValueError('Select one or more distinct pipes.')
    model = wntr.network.WaterNetworkModel(path)
    selected = set(closed_pipes)
    for cname, control in model.controls():
        for action in control.actions():
            target, attr = action.target()
            if getattr(target, 'name', None) in selected and target is model.get_link(target.name):
                raise ValueError(f'Pipe {target.name} has control {cname}; revise the control manually before assessing this outage.')
    for pipe in closed_pipes:
        link = model.get_link(pipe)
        if getattr(link, 'check_valve', False):
            raise ValueError(f'Pipe {pipe} is a check-valve pipe; EPANET does not support manual status changes for CV pipes.')
        link.initial_status = wntr.network.LinkStatus.Closed
    # One hydraulic simulation for the whole combination, not a sum of N−1 results.
    out = run_model(model, folder, label)
    statuses = out.link['status'].loc[:time, list(closed_pipes)]
    if time not in statuses.index or statuses.empty or not (statuses == 0).all().all():
        raise ValueError('Selected pipe closures were not maintained at all reported times through the assessment time.')
    pn = vector(out.node['pressure'], time, names)
    hn = vector(out.node['head'], time, names)
    fraction = pd.Series(service_fraction(pn, p_min), index=names)
    qn = q0 * fraction
    unmet = q0 - qn
    total = float(q0.sum())
    ratio = float(np.clip(100 * qn.sum() / total, 0, 100))
    displayed = float(Decimal(str(ratio)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))
    nodes = pd.DataFrame({
        'Node ID': names, 'Original Demand (L/s)': q0.values,
        'Baseline Pressure (m)': p0.values, 'Outage Pressure (m)': pn.values,
        'Outage Head (m)': hn.values, 'Serviceable Demand (L/s)': qn.values,
        'Unmet Demand (L/s)': unmet.values,
        'Demand Met (%)': (100 * fraction).where(q0 > 0).values,
    })
    result = {
        'Satisfied_Demand (LPS)': float(qn.sum()),
        'Demand_Met_Ratio (%)': displayed,
        'Risk_Index': risk_index(ratio),
        'Negative Pressure Nodes': ', '.join(pn.index[pn < 0]),
        'Unmet Demand Nodes': ', '.join(unmet.index[unmet > 1e-8]),
        'Status': 'OK',
    }
    return result, nodes


def csv_bytes(df):
    return df.to_csv(index=False).encode('utf-8-sig')


st.divider()
uploaded_file = st.file_uploader('Upload EPANET (.inp) File', type=['inp'])
p_min = st.number_input('Minimum service pressure (m)', min_value=0.1, value=15.5, step=0.1)
st.caption('Independent N−1 outages and custom simultaneous N−k outages; DDA pressure post-processing, not a coupled PDD solution. Risk represents consequence, not failure probability.')
if uploaded_file is None:
    st.info('Upload the maximum-hour EPANET design model to begin.')
    st.stop()

raw = uploaded_file.getvalue()
key = hashlib.sha256(raw).hexdigest()
try:
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'network.inp')
        with open(path, 'wb') as f:
            f.write(raw)
        wn = wntr.network.WaterNetworkModel(path)
        names = list(wn.junction_name_list)
        pipes = list(wn.pipe_name_list)
        if not names or not pipes:
            raise ValueError('Network must contain junctions and pipes.')
        if st.session_state.get('baseline_key') != key:
            baseline = run_model(wn, folder, 'baseline')
            st.session_state['baseline'] = baseline
            st.session_state['baseline_key'] = key
        baseline = st.session_state['baseline']
        times = list(baseline.node['pressure'].index)
        expected = pd.DataFrame([expected_demand(wn, t, names) for t in times], index=times)
        if not np.isfinite(expected.to_numpy()).all():
            raise ValueError('Invalid reference demand.')
        # Exclude negative demands (external inflows), not actual consumers.
        expected = expected.clip(lower=0)
        peak = expected.sum(axis=1).idxmax()
        time = st.selectbox('Assessment time (hours from simulation start)', times,
                            index=times.index(peak), format_func=lambda t: f'{t/3600:g} h', key='time_'+key)
        q0 = expected.loc[time]
        total = float(q0.sum())
        if total <= 0:
            raise ValueError('Selected time has no positive reference demand.')
        p0 = vector(baseline.node['pressure'], time, names)
        h0 = vector(baseline.node['head'], time, names)
        s0 = q0 * service_fraction(p0, p_min)
        baseline_status = baseline.link['status'].loc[time, pipes]
        eligible = [p for p in pipes if baseline_status[p] > 0]
        skipped = [p for p in pipes if p not in eligible]
        signature = (key, float(p_min), int(time))
        if st.session_state.get('analysis_signature') != signature:
            st.session_state.pop('analysis', None)
            st.session_state.pop('multi_analysis', None)
            st.session_state['analysis_signature'] = signature
        cols = st.columns(4)
        cols[0].metric('Junctions', len(names))
        cols[1].metric('Pipes', len(pipes))
        cols[2].metric('Reference Demand', f'{total:.2f} L/s')
        cols[3].metric('Intact Serviceability', f'{100*s0.sum()/total:.1f}%')
        st.caption(f'Peak reported demand time: {peak/3600:g} h. Each outage begins at simulation start and is evaluated at the selected time. For a maximum-hour snapshot, upload a steady-state model.')
        if ((p0 < p_min) & (q0 > 0)).any():
            st.warning('The intact network already has demand junctions below minimum pressure. Outage scores include this pre-existing deficit.')
        if skipped:
            st.info('Already closed at assessment time (excluded): ' + ', '.join(skipped))
        tab1, tab2, tab3, tab4, tab5 = st.tabs(['🌐 Network Overview','⚡ Sequential Closure Simulation','🔍 Node & Pressure Diagnostics','📊 Risk Index Analysis','🔗 Multiple Pipe Closure'])
        with tab1:
            st.subheader('Network Components Summary')
            st.dataframe(pd.DataFrame([{'ID': n, 'Length (m)': p.length, 'Diameter (mm)': 1000*p.diameter, 'Roughness': p.roughness} for n,p in wn.pipes()]), use_container_width=True)
            st.subheader('Intact Network at Assessment Time')
            intact = pd.DataFrame({'Node ID': names, 'Reference Demand (L/s)': q0.values, 'Head (m)': h0.values, 'Pressure (m)': p0.values, 'Estimated Serviceable Demand (L/s)': s0.values})
            st.dataframe(intact.round(3), use_container_width=True)
        with tab2:
            st.subheader('Independent Single-Pipe Isolation')
            if st.button('Run Pipe Failure Analysis', type='primary', disabled=not eligible):
                rows, details = [], {}
                progress = st.progress(0)
                status = st.empty()
                for i, pipe in enumerate(eligible):
                    status.text(f'Analyzing {pipe} ({i+1}/{len(eligible)})')
                    try:
                        result, nodes = assess_outage(path, folder, f'outage_{i}', [pipe],
                                                      time, names, q0, p0, p_min)
                        details[pipe] = nodes
                        rows.append({'Closed_Pipe': pipe, **result})
                    except Exception as exc:
                        rows.append({'Closed_Pipe': pipe, 'Satisfied_Demand (LPS)': np.nan, 'Demand_Met_Ratio (%)': np.nan, 'Risk_Index': None, 'Status': f'Not assessed: {exc}'})
                    progress.progress((i+1)/len(eligible))
                status.empty()
                st.session_state['analysis'] = (pd.DataFrame(rows), details)
            analysis = st.session_state.get('analysis')
            if analysis is not None:
                df, details = analysis
                failed = int((df['Status'] != 'OK').sum())
                if failed: st.warning(f'{failed} scenario(s) could not be assessed; no risk score assigned.')
                else: st.success('All eligible isolation scenarios completed.')
                st.dataframe(df.round(3), use_container_width=True)
                st.download_button('Download scenario results (CSV)', csv_bytes(df), 'pipe_risk_results.csv')
        with tab3:
            st.subheader('Node Diagnostics')
            if analysis is not None and analysis[1]:
                details = analysis[1]
                selected = st.selectbox('Closed pipe', list(details))
                st.dataframe(details[selected].round(3), use_container_width=True)
                all_nodes = pd.concat([d.assign(Closed_Pipe=p) for p,d in details.items()], ignore_index=True)
                st.download_button('Download all node results (CSV)', csv_bytes(all_nodes), 'node_diagnostics.csv')
            else: st.info('Run the isolation analysis to generate node results.')
        with tab4:
            st.subheader('Risk Index Classification')
            if analysis is not None:
                df = analysis[0]
                valid = df[df['Status']=='OK']
                counts = valid['Risk_Index'].value_counts().reindex(range(1,6), fill_value=0)
                colors = ['#0284C7','#38BDF8','#EAB308','#F97316','#DC2626']
                for i,col in enumerate(st.columns(5),1):
                    col.markdown(f'<div style="background:{colors[i-1]};color:white;padding:12px;text-align:center;border-radius:8px">Risk {i}<br><b>{counts[i]}</b></div>', unsafe_allow_html=True)
                fig, ax = plt.subplots(figsize=(7,4))
                bars = ax.bar([f'Risk {i}' for i in range(1,6)], counts.values, color=colors)
                ax.bar_label(bars); ax.set_ylabel('Number of pipes'); ax.set_ylim(0,max(1,counts.max()*1.2))
                st.pyplot(fig); plt.close(fig)
                st.dataframe(valid.round(3), use_container_width=True)
            st.table(pd.DataFrame({'Risk Index':[1,2,3,4,5], 'Demand Met (%)':['>80.0','70.1–80.0','60.1–70.0','50.1–60.0','≤50.0'], 'Classification':['Very Low','Low','Moderate','High','Critical']}))
            st.caption('Classification uses the displayed percentage rounded to one decimal. Failed simulations are not classified.')
        with tab5:
            st.subheader('Simultaneous Multiple Pipe Closure (N−k)')
            st.caption('Choose two or more pipes to isolate simultaneously in a fresh model. '
                       'This is one combined outage, independent of the single-pipe results. '
                       'All selected pipes are closed from simulation start.')
            selected_pipes = st.multiselect(
                'Select pipes to close together', eligible,
                key=f'multi_pipes_{key}_{int(time)}')
            combination = tuple(sorted(selected_pipes))
            if len(combination) < 2:
                st.info('Select at least two open pipes to run a combined outage.')
            if st.button('Run Combined Closure', type='primary',
                         disabled=len(combination) < 2, key='run_multi'):
                st.session_state.pop('multi_analysis', None)
                with st.spinner('Simulating all selected pipe closures together...'):
                    try:
                        result, nodes = assess_outage(
                            path, folder, 'combined_outage', combination,
                            time, names, q0, p0, p_min)
                        st.session_state['multi_analysis'] = (combination, result, nodes)
                    except Exception as exc:
                        st.session_state['multi_analysis'] = (
                            combination, {'Status': f'Not assessed: {exc}'}, None)
            multi = st.session_state.get('multi_analysis')
            if multi is not None and multi[0] == combination:
                closed, result, nodes = multi
                if result['Status'] != 'OK':
                    st.error(result['Status'])
                    st.caption('No risk score was assigned to this failed simulation.')
                else:
                    st.success(f'Combined outage completed (N−{len(closed)}).')
                    st.write('Closed pipes: ' + ', '.join(closed))
                    satisfied = result['Satisfied_Demand (LPS)']
                    unmet_total = float(nodes['Unmet Demand (L/s)'].sum())
                    affected = int((nodes['Unmet Demand (L/s)'] > 1e-8).sum())
                    mc = st.columns(3)
                    mc[0].metric('Demand Met Ratio', f"{result['Demand_Met_Ratio (%)']:.1f}%")
                    mc[1].metric('Scenario Risk Index', f"{result['Risk_Index']} / 5")
                    mc[2].metric('Affected Demand Junctions', f'{affected} / {int((q0 > 0).sum())}')
                    mc = st.columns(3)
                    mc[0].metric('Satisfied Demand', f'{satisfied:.3f} L/s')
                    mc[1].metric('Unmet Demand', f'{unmet_total:.3f} L/s')
                    mc[2].metric('Minimum Junction Pressure',
                                 f"{nodes['Outage Pressure (m)'].min():.2f} m")
                    st.caption('Risk Index classifies the combined scenario, not each individual pipe. '
                               'The same pressure threshold and serviceability equation are used.')
                    st.subheader('Combined Outage — Node Diagnostics')
                    st.dataframe(nodes.round(3), use_container_width=True)
                    st.subheader('Pressure Comparison')
                    fig, ax = plt.subplots(figsize=(max(8, min(18, len(names)*0.4)), 4))
                    x = np.arange(len(names))
                    ax.plot(x, nodes['Baseline Pressure (m)'], 'o-', label='Before closure',
                            color='#94A3B8', markersize=3)
                    ax.plot(x, nodes['Outage Pressure (m)'], 'o-', label='After combined closure',
                            color='#0284C7', markersize=3)
                    ax.axhline(p_min, color='#DC2626', linestyle='--', label=f'Minimum {p_min:g} m')
                    ax.set_xticks(x, labels=names, rotation=90)
                    ax.set_ylabel('Pressure (m)')
                    ax.set_xlabel('Junction')
                    ax.legend()
                    fig.tight_layout()
                    st.pyplot(fig)
                    plt.close(fig)
                    metadata = {
                        'Closed Pipes': ', '.join(closed), 'Pipe Count': len(closed),
                        'Assessment Time (h)': time / 3600, 'Minimum Pressure (m)': p_min
                    }
                    summary = pd.DataFrame([{**metadata, 'Original Demand (L/s)': total,
                                             'Unmet Demand (L/s)': unmet_total,
                                             'Affected Demand Junctions': affected, **result}])
                    export_nodes = nodes.assign(**metadata)
                    d1, d2 = st.columns(2)
                    d1.download_button('Download Combined Summary (CSV)', csv_bytes(summary),
                                       'combined_closure_summary.csv', key='multi_summary')
                    d2.download_button('Download Combined Node Results (CSV)', csv_bytes(export_nodes),
                                       'combined_closure_nodes.csv', key='multi_nodes')
            elif multi is not None:
                st.caption('Selection changed. Run Combined Closure again to calculate this combination.')
except Exception as exc:
    st.error(f'Network assessment could not be completed: {exc}')
