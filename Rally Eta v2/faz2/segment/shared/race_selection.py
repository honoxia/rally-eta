"""Race selection and durable widget values, independent of page cleanup."""
from copy import deepcopy
from datetime import datetime
from functools import wraps
import streamlit as st

from src.scraper.rally_catalog import fetch_rallies


def retain_widgets(*keys):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            saved = st.session_state.setdefault('race_ui_values', {})
            for key in keys:
                if key not in st.session_state and key in saved:
                    st.session_state[key] = deepcopy(saved[key])
            try:
                return function(*args, **kwargs)
            finally:
                for key in keys:
                    if key in st.session_state:
                        saved[key] = deepcopy(st.session_state[key])
        return wrapped
    return decorate


def race_picker(prefix, url_key, default_url=''):
    # Keep list choices separate from the applied race and its result snapshot.
    @retain_widgets(url_key, prefix + '_year', prefix + '_choice')
    def content():
        with st.expander('TOSFED’den yarış seç', expanded=not bool(default_url)):
            year = st.number_input('Yarış yılı', min_value=2023, max_value=datetime.now().year,
                                   value=datetime.now().year, key=prefix + '_year')
            if st.button('Yarış listesini getir / yenile', key=prefix + '_list'):
                try:
                    races = fetch_rallies(year)
                    st.session_state['tosfed_catalog'] = races
                    st.session_state['tosfed_catalog_year'] = year
                    st.session_state.pop(prefix + '_catalog_error', None)
                except Exception as exc:
                    st.session_state[prefix + '_catalog_error'] = f'Yarış listesi alınamadı: {exc}'
            if st.session_state.get(prefix + '_catalog_error'):
                st.warning(st.session_state[prefix + '_catalog_error'])
            races = st.session_state.get('tosfed_catalog', [])
            if races:
                st.caption(f"TOSFED yarış listesi · {st.session_state['tosfed_catalog_year']}")
                choices = {race['url']: race for race in races}
                # Include a selected race even if a different year is loaded.
                selected = st.session_state.get(prefix + '_choice')
                if selected and selected not in choices:
                    choices[selected] = {'name': 'Önceki seçiminiz', 'date': '', 'url': selected}
                choice = st.selectbox('Yarış', [None, *choices], key=prefix + '_choice',
                    format_func=lambda url: 'Yarış seçin' if url is None else
                    f"{choices[url]['date']} · {choices[url]['name']}")
                if st.button('Bu yarışı seç', key=prefix + '_apply', disabled=choice is None):
                    st.session_state[url_key] = choice
                    st.session_state['selected_race_url'] = choice
                st.caption('Listeden seçim tabloyu değiştirmez. Aşağıdaki düğmeyle yarışı açın veya kontrolü uygulayın.')
        return st.text_input('TOSFED yarış sonuç adresi', value=default_url,
                             key=url_key, placeholder='https://www.tosfedsonuc.org.tr/yaris/224/ralli_etap_sonuclari/')
    return content()
