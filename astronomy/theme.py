from textwrap import dedent
from pathlib import Path
import streamlit as st


def inject_original_styles(root: Path) -> None:
    """Load the original Flask site's stylesheets and adapt Streamlit's shell."""

    css_directory = root / "assets" / "css"

    css_files = [
        css_directory / "bootstrap.min.css",
        css_directory / "style.css",
        css_directory / "custom-style.css",
        css_directory / "responsive.css",
        css_directory / "jquery.mCustomScrollbar.min.css",
    ]

    original_css = []

    for path in css_files:
        if path.exists():
            original_css.append(
                path.read_text(encoding="utf-8", errors="replace")
            )

    combined_css = "\n".join(original_css)

    overrides = """
    @import url('https://fonts.googleapis.com/css?family=Poppins:400,500,600,700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Poppins', sans-serif !important;
    }

    .stApp {
        background: #ffffff;
        color: #666666;
    }

    [data-testid="stHeader"],
    [data-testid="stToolbar"],
    [data-testid="stSidebar"],
    [data-testid="stDecoration"] {
        display: none !important;
    }

    .block-container {
        max-width: 100% !important;
        padding: 0 !important;
        margin: 0 !important;
    }

    [data-testid="stMainBlockContainer"] {
        padding-top: 0 !important;
    }

    .site-navbar {
        width: 100%;
        min-height: 70px;
        padding: 12px 5%;
        display: flex;
        align-items: center;
        justify-content: space-between;
        background: #f8f9fa;
        border-bottom: 1px solid #eeeeee;
        box-sizing: border-box;
    }

    .site-navbar .navbar-brand {
        color: #222222 !important;
        font-size: 22px;
        font-weight: 600;
        text-decoration: none;
        white-space: nowrap;
    }

    .site-navbar .navbar-nav {
        display: flex;
        flex-direction: row;
        align-items: center;
        gap: 28px;
    }

    .site-navbar .nav-link {
        color: #222222 !important;
        font-size: 15px;
        font-weight: 500;
        text-decoration: none;
        padding: 10px 0;
    }

    .site-navbar .nav-link:hover,
    .site-navbar .nav-link.active {
        color: #9966cc !important;
    }

    .site-navbar .navbar-toggler {
        display: none;
    }

    .banner_section {
        width: 100%;
        padding: 50px 0;
        box-sizing: border-box;
    }

    .banner_section > .container-fluid {
        width: 100%;
        padding: 0;
    }

    .banner_section > .container-fluid > .row {
        margin: 0;
    }

    .banner_section .container {
        width: 100%;
        max-width: 1140px;
        margin: 0 auto;
        padding: 0 15px;
        box-sizing: border-box;
    }

    .contact_section {
        width: 100%;
        background: #f4f4f4;
        padding: 50px 0;
        box-sizing: border-box;
    }

    .contact_section .container {
        max-width: 1140px;
        margin: 0 auto;
        padding: 0 15px;
        box-sizing: border-box;
    }

    .contact_taital {
        text-align: center;
        font-size: 32px;
        font-weight: 600;
        margin-bottom: 30px;
    }

    .site-contact-form {
        max-width: 650px;
        margin: 0 auto 30px;
    }

    .site-contact-form input,
    .site-contact-form textarea {
        width: 100%;
        padding: 12px 15px;
        margin-bottom: 15px;
        border: 1px solid #dddddd;
        border-radius: 3px;
        box-sizing: border-box;
        font-family: 'Poppins', sans-serif;
    }

    .site-contact-form textarea {
        min-height: 120px;
        resize: vertical;
    }

    .site-map {
        width: 100%;
        height: 368px;
        border: 0;
    }

    .location_main {
        text-align: center;
        margin: 30px 0;
    }

    .location_main a {
        color: #666666;
        text-decoration: none;
    }

    .social_icon {
        text-align: center;
        margin: 20px 0;
    }

    .social_icon a {
        color: #666666;
        margin: 0 12px;
        text-decoration: none;
    }

    .copyright_section {
        width: 100%;
        background: #252525;
        color: #ffffff;
        padding: 20px 10px;
        text-align: center;
        box-sizing: border-box;
    }

    .copyright_text {
        margin: 0;
        font-size: 13px;
        color: #ffffff;
    }

    .copyright_text a {
        color: #ffffff;
    }

    .stButton button,
    .stDownloadButton button {
        border-radius: 3px;
        font-family: 'Poppins', sans-serif;
    }

    @media (max-width: 768px) {
        .site-navbar {
            flex-wrap: wrap;
            padding: 12px 18px;
        }

        .site-navbar .navbar-nav {
            gap: 12px;
            flex-wrap: wrap;
        }

        .banner_section {
            padding: 25px 0;
        }

        .contact_section {
            padding: 30px 0;
        }
    }
    """

    st.markdown(
        f"<style>{combined_css}\n{overrides}</style>",
        unsafe_allow_html=True,
    )

def render_navigation() -> str:
    pages = {
        "Home": "Home",
        "Stars DB": "Stars DB",
        "Database Queries": "Database Queries",
        "Star Details": "Star Details",
        "Upload Image": "Upload Image",
    }

    requested_page = st.query_params.get("page", "Home")
    signed_in = st.session_state.get("user_id") is not None
    username = st.session_state.get("username", "")

    if requested_page not in pages and requested_page not in {"Login", "Register", "Logout"}:
        requested_page = "Home"

    # Use Streamlit controls rather than ordinary HTML anchors. Full browser
    # navigations can create a new Streamlit session and discard login state.
    nav_items = [("Astronomy Database", "Home")]
    nav_items.extend(pages.items())
    if signed_in:
        nav_items.append((f"Signed in: {username}", None))
        nav_items.append(("Logout", "Logout"))
    else:
        nav_items.extend([("Register", "Register"), ("Login", "Login")])

    widths = [2.2] + [1.0] * (len(nav_items) - 1)
    columns = st.columns(widths, vertical_alignment="center")
    for index, (column, (label, target)) in enumerate(zip(columns, nav_items)):
        with column:
            if target is None:
                st.markdown(
                    f'<div class="nav-session-label">{label}</div>',
                    unsafe_allow_html=True,
                )
            elif st.button(
                label,
                key=f"site_nav_{index}_{target.lower().replace(' ', '_')}",
                use_container_width=True,
                type="tertiary",
            ):
                st.query_params["page"] = target
                st.rerun()

    return requested_page


def render_footer() -> None:
    footer_html = """
    <div class="contact_section layout_padding">
        <div class="container">
            <div class="row">
                <div class="col-md-12">
                    <h1 class="contact_taital">Get In Touch</h1>
                </div>
            </div>

            <div class="contact_section_2">
                <div class="mail_section map_form_container">
                    <form class="site-contact-form" action="#">
                        <input type="text" class="mail_text" placeholder="Name" name="Name">
                        <input type="text" class="mail_text" placeholder="Phone Number" name="Phone Number">
                        <input type="email" class="mail_text" placeholder="Email" name="Email">
                        <textarea class="massage-bt" placeholder="Massage" rows="5" name="Massage"></textarea>

                        <div class="map_btn_main">
                            <div class="send_bt">
                                <a href="#">Send Now</a>
                            </div>
                            <div class="map_bt">
                                <a href="#site-map">Map</a>
                            </div>
                        </div>
                    </form>

                    <div class="map_main map_container" id="site-map">
                        <div class="map-responsive">
                            <iframe
                                class="site-map"
                                src="https://www.google.com/maps/embed?pb=!1m18!1m12!1m3!1d7789.35495849621!2d-98.62319888220524!3d29.58149047517592!2m3!1f0!2f0!3f0!3m2!1i1024!2i768!4f13.1!3m3!1m2!1s0x865c667dd6657fdd%3A0x24e55c903c3a270c!2sThe%20University%20of%20Texas%20at%20San%20Antonio!5e0!3m2!1sen!2sus!4v1794404753128!5m2!1sen!2sus"
                                allowfullscreen
                                loading="lazy">
                            </iframe>
                        </div>
                    </div>
                </div>
            </div>

            <div class="location_main">
                <div class="location_text">
                    <ul>
                        <li>
                            <a href="#">
                                <span class="padding_left_15">(+1) 210-710-2820</span>
                            </a>
                        </li>
                        <li>
                            <a href="mailto:narfy55+webiste@gmail.com">
                                <span class="padding_left_15">narfy55+webiste@gmail.com</span>
                            </a>
                        </li>
                    </ul>
                </div>
            </div>

            <div class="social_icon">
                <ul>
                    <li><a href="#"><i class="fa fa-facebook"></i></a></li>
                    <li><a href="#"><i class="fa fa-twitter"></i></a></li>
                    <li><a href="#"><i class="fa fa-linkedin"></i></a></li>
                    <li><a href="#"><i class="fa fa-instagram"></i></a></li>
                </ul>
            </div>
        </div>
    </div>

    <div class="copyright_section">
        <div class="container">
            <p class="copyright_text">
                2020 All Rights Reserved. Design by
                <a href="https://html.design">Free Html Templates</a>.
                Distributed by
                <a href="https://themewagon.com">ThemeWagon</a>.
            </p>
        </div>
    </div>
    """

    st.html(dedent(footer_html))