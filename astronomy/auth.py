"""Registration and login for the existing PostgreSQL Users table.

Passwords are stored as bcrypt hashes compatible with Flask-Bcrypt.
No schema creation or migration is performed here.
"""
import re

import bcrypt
import streamlit as st


def current_user(conn):
    user_id = st.session_state.get("user_id")
    if user_id is None:
        return None

    with conn.cursor() as cur:
        cur.execute(
            'SELECT id, first_name, last_name, username, email_address '
            'FROM "Users" WHERE id = %s',
            (user_id,),
        )
        row = cur.fetchone()

    if row is None:
        logout_user()
        return None

    return {
        "id": row[0],
        "first_name": row[1],
        "last_name": row[2],
        "username": row[3],
        "email_address": row[4],
    }


def logout_user():
    st.session_state.pop("user_id", None)
    st.session_state.pop("username", None)


def authenticate_user(conn, username, password):
    with conn.cursor() as cur:
        cur.execute(
            'SELECT id, username, password_hash FROM "Users" WHERE username = %s',
            (username.strip(),),
        )
        row = cur.fetchone()

    if row is None:
        return None

    try:
        valid = bcrypt.checkpw(
            password.encode("utf-8"),
            row[2].encode("utf-8"),
        )
    except (ValueError, TypeError):
        valid = False

    return {"id": row[0], "username": row[1]} if valid else None


def register_user(conn, username, email, password, confirmation):
    username = username.strip()
    email = email.strip()

    if not 2 <= len(username) <= 15:
        return "Username must be between 2 and 15 characters."
    if len(email) > 50 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        return "Enter a valid email address (maximum 50 characters)."
    if len(password) < 6:
        return "Password must be at least 6 characters."
    if password != confirmation:
        return "The password confirmation does not match."

    with conn.cursor() as cur:
        cur.execute(
            'SELECT username, email_address FROM "Users" '
            'WHERE username = %s OR email_address = %s',
            (username, email),
        )
        existing = cur.fetchone()

        if existing:
            if existing[0] == username:
                return "That username is already in use."
            return "That email address is already registered."

        password_hash = bcrypt.hashpw(
            password.encode("utf-8"),
            bcrypt.gensalt(),
        ).decode("utf-8")

        cur.execute(
            'INSERT INTO "Users" (username, email_address, password_hash) '
            'VALUES (%s, %s, %s) RETURNING id',
            (username, email, password_hash),
        )
        user_id = cur.fetchone()[0]

    conn.commit()
    return {"id": user_id, "username": username}


def render_auth_page(conn, page):
    if page == "Logout":
        if st.session_state.get("user_id") is not None:
            username = st.session_state.get("username", "user")
            logout_user()
            st.session_state["auth_notice"] = f"Signed out {username}."
            st.rerun()
        notice = st.session_state.pop("auth_notice", None)
        if notice:
            st.success(notice)
        else:
            st.info("You are not currently signed in.")
        if st.button("Return Home"):
            st.query_params["page"] = "Home"
            st.rerun()
        return

    if page == "Register":
        st.title("Account Registration")
        st.write("Create an account to upload and identify astronomical images.")

        with st.form("register_form"):
            username = st.text_input("Username", max_chars=15)
            email = st.text_input("Email Address", max_chars=50)
            password = st.text_input("Password", type="password")
            confirmation = st.text_input("Confirm Password", type="password")
            submitted = st.form_submit_button("Create Account", use_container_width=True)

        if submitted:
            try:
                result = register_user(conn, username, email, password, confirmation)
                if isinstance(result, str):
                    st.error(result)
                else:
                    st.success("Successfully registered. You can now sign in.")
                    st.query_params["page"] = "Login"
                    st.rerun()
            except Exception:
                conn.rollback()
                st.error("Registration could not be completed. Check the database connection and try again.")

        st.caption("Already have an account?")
        if st.button("Sign In", key="register_signin"):
            st.query_params["page"] = "Login"
            st.rerun()

    elif page == "Login":
        st.title("Please Login")
        notice = st.session_state.pop("auth_notice", None)
        if notice:
            st.success(notice)

        if st.session_state.get("user_id") is not None:
            signed_in_as = st.session_state.get("username", "your account")
            st.success(f"You are signed in as {signed_in_as}.")
            if st.button("Sign Out", key="login_signout", use_container_width=True):
                logout_user()
                st.session_state["auth_notice"] = f"Signed out {signed_in_as}."
                st.rerun()
            st.divider()

        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign In", use_container_width=True)

        if submitted:
            try:
                user = authenticate_user(conn, username, password)
                if user:
                    st.session_state["user_id"] = user["id"]
                    st.session_state["username"] = user["username"]
                    st.success(f"Successfully logged in as {user['username']}.")
                    st.query_params["page"] = "Home"
                    st.rerun()
                else:
                    st.error("Username/password do not match.")
            except Exception:
                st.error("Sign in could not be completed. Check the database connection and try again.")

        st.caption("Don't have an account?")
        if st.button("Register Account", key="login_register"):
            st.query_params["page"] = "Register"
            st.rerun()

