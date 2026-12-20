"""Theme changes must preserve chart data and figures shared between sessions."""
import unittest
from unittest.mock import patch

import plotly.graph_objects as go
from streamlit.testing.v1 import AppTest

from dashboard import appearance
from dashboard.style import style_figure


class AppearanceTests(unittest.TestCase):
    def test_light_copy_preserves_data_and_original(self):
        original = go.Figure(go.Scatter(x=['#e6edf7'], y=[42], customdata=['#59adff'],
                                       marker_color='#59adff'))
        original.update_layout(paper_bgcolor='#101b2d', font_color='#e6edf7')
        before = original.to_json()
        with patch.object(appearance, 'mode', return_value='light'):
            light = appearance.themed_figure(original)
        self.assertEqual(light.data[0].x, original.data[0].x)
        self.assertEqual(light.data[0].customdata, original.data[0].customdata)
        self.assertEqual(light.data[0].y, original.data[0].y)
        self.assertEqual(light.layout.paper_bgcolor, '#ffffff')
        self.assertEqual(light.data[0].marker.color, '#1769b3')
        self.assertEqual(original.to_json(), before)

    def test_style_still_updates_in_place(self):
        figure = go.Figure(go.Scatter(x=[1, 2], y=[3, 4], marker_color='#59adff'))
        with patch.object(appearance, 'mode', return_value='light'), \
             patch('dashboard.style.mode', return_value='light'):
            result = style_figure(figure)
        self.assertIs(result, figure)
        self.assertEqual(figure.layout.font.color, '#17263d')
        self.assertEqual(figure.data[0].y, (3, 4))

    def test_browser_preferences_are_session_local(self):
        script = 'from dashboard.appearance import mode; import streamlit as st; st.write(mode())'
        light = AppTest.from_string(script)
        dark = AppTest.from_string(script)
        light.session_state['appearance_sync'] = {'mode': 'light'}
        dark.session_state['appearance_sync'] = {'mode': 'dark'}
        for app, expected in [(light, 'light'), (dark, 'dark'), (light, 'light')]:
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(app.markdown[0].value, expected)

    def test_restored_presentation_uses_legacy_chart_style(self):
        figure = go.Figure(go.Scatter(x=[1], y=[2]))
        with patch('dashboard.style.presentation', return_value=appearance.RESTORED):
            style_figure(figure)
        self.assertEqual(figure.layout.template.layout.paper_bgcolor, 'white')
        self.assertEqual(figure.layout.font.color, '#172033')
        self.assertEqual(figure.data[0].y, (2,))
