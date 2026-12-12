
import streamlit as st
import pandas as pd
import streamlit.components.v1 as components
from styles import load_css
from database import (
    init_db, normalize_id, get_person, get_equipment_overview,
    get_equipment_inventory, rent_equipment, get_active_rentals, return_rental
)

# Load styling
st.markdown(load_css(), unsafe_allow_html=True)

# Build project.db / add the rentals tables if they aren't there yet
init_db()

# Header
header_col, clock_col = st.columns([3, 1])

with header_col:
    st.title("Equipment Management")
    st.caption("DeVries Gym Management System")

with clock_col:
    clock_html = """
    <div style="font-family: sans-serif; color: #E8EDE9;">
        <div id="time" style="font-size: 28px; font-weight: bold;"></div>
        <div id="date" style="font-size: 13px; opacity: 0.8;"></div>
    </div>

    <script>
    function updateClock() {
        const now = new Date();

        document.getElementById('time').innerText =
            now.toLocaleTimeString('en-US', {
                hour: 'numeric',
                minute: '2-digit',
                second: '2-digit'
            });

        document.getElementById('date').innerText =
            now.toLocaleDateString('en-US', {
                weekday: 'long',
                month: 'long',
                day: 'numeric'
            });
    }

    setInterval(updateClock, 1000);
    updateClock();
    </script>
    """

    components.html(clock_html, height=65)

st.divider()

# Overview
st.subheader("Equipment Overview")

total_items, available_items, checked_out, active_rentals = get_equipment_overview()

col1, col2, col3, col4 = st.columns(4)

col1.metric("Total Equipment", total_items)
col2.metric("Available", available_items)
col3.metric("Checked Out", checked_out)
col4.metric("Active Rentals", active_rentals)

st.divider()

# Equipment inventory
st.subheader("Equipment Inventory")

inventory = get_equipment_inventory()

st.dataframe(
    inventory,
    use_container_width=True,
    hide_index=True
)

st.divider()

# Messages from the last button press (shown after the page reloads)
if "rental_message" in st.session_state:
    st.success(st.session_state.pop("rental_message"))

# Rental actions
rental_tab, return_tab = st.tabs(["Check Out Equipment", "Return Equipment"])

# CHECK OUT
with rental_tab:

    st.subheader("New Equipment Rental")

    in_stock = inventory[inventory["Available"] > 0]

    if not in_stock.empty:

        borrower_id = st.text_input(
            "Student / Staff ID",
            placeholder="Enter ID"
        )

        # Look up the name from the roster so it's never typed twice
        person_id = normalize_id(borrower_id)
        person = get_person(person_id) if person_id else None

        if borrower_id.strip() and person:
            st.caption(f"Borrower: **{person['name']}** ({person['role']})")
        elif borrower_id.strip():
            st.caption("No one with that ID on the roster yet.")

        equipment_names = dict(zip(in_stock["Equipment"], in_stock["ID"]))

        selected_equipment = st.selectbox(
            "Select Equipment",
            list(equipment_names)
        )

        quantity = st.number_input(
            "Quantity",
            min_value=1,
            value=1,
            step=1
        )

        if st.button("Check Out Equipment", use_container_width=True):

            if person_id is None:
                st.error("Please enter a valid ID number (digits only).")

            else:
                ok, message = rent_equipment(
                    person_id,
                    equipment_names[selected_equipment],
                    int(quantity)
                )

                if ok:
                    st.session_state.rental_message = message
                    st.rerun()
                else:
                    st.error(message)

    else:
        st.info("No equipment is currently available.")

# RETURN
with return_tab:

    st.subheader("Equipment Returns")

    rentals_df = get_active_rentals()

    if not rentals_df.empty:

        labels = {
            row["Rental ID"]: f'#{row["Rental ID"]} - {row["Borrower"]} - '
                              f'{row["Quantity"]} × {row["Equipment"]}'
            for _, row in rentals_df.iterrows()
        }

        selected_rental = st.selectbox(
            "Select Rental",
            list(labels),
            format_func=labels.get
        )

        rental = rentals_df[rentals_df["Rental ID"] == selected_rental].iloc[0]

        st.write("**Borrower:**", rental["Borrower"])
        st.write("**Equipment:**", rental["Equipment"])
        st.write("**Quantity:**", int(rental["Quantity"]))
        st.write("**Checked Out:**", rental["Checkout Time"])

        if st.button("Complete Return", use_container_width=True):

            ok, message = return_rental(int(selected_rental))

            if ok:
                st.session_state.rental_message = message
                st.rerun()
            else:
                st.error(message)

    else:
        st.info("There are no active equipment rentals.")

st.divider()

# Active rentals
st.subheader("Currently Checked Out")

if not rentals_df.empty:

    st.dataframe(
        rentals_df,
        use_container_width=True,
        hide_index=True
    )

else:
    st.success("All equipment has been returned.")

st.divider()

# Attention needed
st.subheader("Attention Needed")

if checked_out > 0:
    st.warning(f"{checked_out} pieces of equipment are currently checked out.")
else:
    st.success("All equipment is available.")
