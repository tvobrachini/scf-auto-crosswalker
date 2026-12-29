import streamlit as st


def inject_premium_css():
    """Injects custom CSS for a premium, modern dashboard look."""
    st.markdown(
        """
    <style>
        /* Main Layout */
        .stApp {
            background-color: #0a0a0a;
            color: #ededed;
            font-family: 'Inter', sans-serif;
        }

        /* Headers & Text */
        h1, h2, h3 {
            color: #ffffff !important;
            font-weight: 700 !important;
            letter-spacing: -0.02em;
        }

        /* Sidebar Styling */
        [data-testid="stSidebar"] {
            background-color: #121212 !important;
            border-right: 1px solid rgba(255,255,255,0.05);
        }

        /* Primary Buttons */
        .stButton button[kind="primary"],
        .stButton button[data-testid="stBaseButton-primary"],
        [data-testid="stDownloadButton"] button[kind="primary"],
        [data-testid="stDownloadButton"] button[data-testid="stBaseButton-primary"] {
            background: linear-gradient(135deg, #8A05BE 0%, #4338ca 100%);
            color: #ffffff;
            border: none;
            border-radius: 8px;
            padding: 0.5rem 1rem;
            font-weight: 500;
            transition: opacity 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
        }
        .stButton button[kind="primary"]:hover,
        .stButton button[data-testid="stBaseButton-primary"]:hover,
        [data-testid="stDownloadButton"] button[kind="primary"]:hover,
        [data-testid="stDownloadButton"] button[data-testid="stBaseButton-primary"]:hover {
            opacity: 0.9;
            transform: translateY(-1px);
            box-shadow: 0 4px 12px rgba(138,5,190,0.3);
        }

        /* Secondary Buttons */
        .stButton button[kind="secondary"],
        .stButton button[data-testid="stBaseButton-secondary"],
        [data-testid="stDownloadButton"] button[kind="secondary"],
        [data-testid="stDownloadButton"] button[data-testid="stBaseButton-secondary"] {
            background-color: #18181b;
            color: #ededed;
            border: 1px solid rgba(255,255,255,0.18);
            border-radius: 8px;
            padding: 0.5rem 1rem;
            font-weight: 500;
            transition: background-color 0.2s ease, border-color 0.2s ease;
        }
        .stButton button[kind="secondary"]:hover,
        .stButton button[data-testid="stBaseButton-secondary"]:hover,
        [data-testid="stDownloadButton"] button[kind="secondary"]:hover,
        [data-testid="stDownloadButton"] button[data-testid="stBaseButton-secondary"]:hover {
            background-color: #222228;
            border-color: rgba(138,5,190,0.65);
        }

        /* Keyboard Focus */
        .stApp :focus-visible {
            outline: 2px solid #c084fc;
            outline-offset: 2px;
        }

        /* Reduced Motion */
        @media (prefers-reduced-motion: reduce) {
            .stButton button[kind="primary"],
            .stButton button[data-testid="stBaseButton-primary"],
            [data-testid="stDownloadButton"] button[kind="primary"],
            [data-testid="stDownloadButton"] button[data-testid="stBaseButton-primary"],
            .stButton button[kind="secondary"],
            .stButton button[data-testid="stBaseButton-secondary"],
            [data-testid="stDownloadButton"] button[kind="secondary"],
            [data-testid="stDownloadButton"] button[data-testid="stBaseButton-secondary"] {
                transition: none;
            }
            .stButton button[kind="primary"]:hover,
            .stButton button[data-testid="stBaseButton-primary"]:hover,
            [data-testid="stDownloadButton"] button[kind="primary"]:hover,
            [data-testid="stDownloadButton"] button[data-testid="stBaseButton-primary"]:hover {
                transform: none;
            }
        }

        /* Alerts */
        [data-testid="stAlert"] [data-testid="stAlertContentInfo"] {
            color: #c7e2ff;
        }

        /* Dataframes/Tables */
        [data-testid="stDataFrame"] {
            border-radius: 8px;
            overflow: hidden;
            border: 1px solid rgba(255,255,255,0.1);
        }

        /* File Uploader */
        [data-testid="stFileUploader"] {
            border: 1px dashed rgba(138,5,190,0.4);
            border-radius: 8px;
            background-color: rgba(255,255,255,0.02);
        }
    </style>
    """,
        unsafe_allow_html=True,
    )
