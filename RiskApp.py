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
