"""Paginated PDF presentation of the structured Phase 9C report."""

from unicodedata import normalize


def printable(value):
    return normalize("NFKD", str(value)).encode("latin-1", errors="replace").decode("latin-1")


def formatted(value, digits=1):
    return "N/A" if value is None else f"{float(value):,.{digits}f}"


def write_pdf(report, path):
    render_pdf(report).output(str(path), "F")


def render_pdf(report):
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise RuntimeError("PDF export requires the optional PDF dependency in decision_support/requirements-pdf.txt") from exc

    accent = (16, 104, 95)
    ink = (26, 44, 49)
    muted = (79, 103, 104)

    class ReleasePDF(FPDF):
        def header(self):
            self.set_font("Helvetica", "B", 9)
            self.set_text_color(*accent)
            self.cell(0, 7, "CHARGEIQ  /  DECISION SUPPORT", ln=1)
            self.set_draw_color(186, 208, 203)
            self.line(15, 21, 195, 21)
            self.ln(6)

        def footer(self):
            self.set_y(-13)
            self.set_font("Helvetica", "", 8)
            self.set_text_color(*muted)
            self.cell(90, 6, "ChargeIQ  /  Phase 9C")
            self.cell(90, 6, f"{self.page_no()} / {{nb}}", align="R")

    pdf = ReleasePDF(format="A4")
    pdf.set_margins(15, 12, 15)
    pdf.set_auto_page_break(True, 17)
    pdf.alias_nb_pages()
    pdf.set_title(report["title"])
    pdf.set_author("ChargeIQ")
    pdf.set_compression(False)

    def title(text, size=20):
        pdf.set_text_color(*ink)
        pdf.set_font("Helvetica", "B", size)
        pdf.multi_cell(0, 8 if size > 14 else 6, printable(text))
        pdf.ln(2)

    def paragraph(text):
        pdf.set_text_color(*muted)
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 4.8, printable(text), align="L")
        pdf.ln(2)

    def grid(headers, rows, widths):
        def table_header():
            pdf.set_fill_color(*accent)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Helvetica", "B", 8)
            for width, header in zip(widths, headers):
                pdf.cell(width, 7, printable(header), fill=True)
            pdf.ln(7)

        if pdf.get_y() > 251:
            pdf.add_page()
        table_header()
        for index, row in enumerate(rows):
            if pdf.get_y() > 266:
                pdf.add_page()
                table_header()
            pdf.set_fill_color(233, 244, 241) if index % 2 == 0 else pdf.set_fill_color(247, 249, 248)
            pdf.set_text_color(*ink)
            pdf.set_font("Helvetica", "", 8)
            for width, value in zip(widths, row):
                text = printable(value)
                while pdf.get_string_width(text) > width - 2 and len(text) > 4:
                    text = text[:-4].rstrip() + "..."
                pdf.cell(width, 6, text, fill=True)
            pdf.ln(6)
        pdf.ln(4)

    pdf.add_page()
    title("Infrastructure decision support", 23)
    paragraph(f"Historical archive from {report['archive_start']} through {report['archive_end']} "
              f"({report['timezone']}). Exploratory infrastructure assessments and hypothetical scenarios.")
    historical = report["historical"]
    title("Historical archive", 14)
    paragraph(f"{historical['sessions']:,} archived sessions delivered "
              f"{historical['total_energy_kwh']:,.0f} kWh. The historical transport catalog covers "
              f"{historical['located_site_groups']} located site groups and {historical['located_sessions']:,} sessions.")
    grid(("Year", "Sessions", "Delivered kWh", "Arrival days", "Observed ports", "Occupied port-h"), (
        (str(row["year"]) + ("*" if row["partial_year"] else ""), f"{row['sessions']:,}",
         formatted(row["total_energy_kwh"], 0), row["arrival_days"], row["distinct_observed_ports"],
         formatted(row["occupied_port_seconds"] / 3600, 0) if row["occupied_port_seconds"] is not None else "N/A")
        for row in historical["yearly_baselines"]), (19, 26, 39, 26, 32, 38))
    paragraph("* Partial archive year. Observed ports are distinct recorded equipment IDs over the period. "
              "Occupied port-hours describe verified connections and include connected idle time.")
    env = historical["hive_reported_environmental_estimates"]
    title("Historical sustainability", 14)
    paragraph(f"Hive source-reported estimates were {formatted(env['reported_ghg_savings_kg'], 0)} kg of GHG savings "
              f"({env['reported_ghg_rows']:,} reported rows) and {formatted(env['reported_gasoline_savings_gallons'], 0)} "
              f"US gallons of gasoline savings ({env['reported_gasoline_rows']:,} reported rows).")
    title("Forecast performance", 14)
    paragraph("Phase 8 validation-selected models and the seasonal-naive benchmark. The held-out year is 2020. "
              "MAE and RMSE are in daily kWh or daily sessions as labeled.")
    grid(("Target", "Model", "Evaluation", "Rows", "MAE", "RMSE", "WAPE %"), (
        ("Energy (kWh)" if row["prediction_target"] == "energy_kwh" else "Sessions",
         row["model"].replace("_", " "), row["evaluation"], row["rows"],
         formatted(row["mae"], 2), formatted(row["rmse"], 2), formatted(row["wape_pct"], 2))
        for row in report["forecasting"]["metrics"] if row["recommended"] or row["model"] == "seasonal_naive"),
        (25, 44, 28, 16, 23, 22, 22))

    pdf.add_page()
    title("Exploratory candidate rankings")
    assessment = report["candidate_assessment"]
    scored = [row for row in assessment["candidates"] if row["rank"] is not None]
    cases = assessment["weight_cases"]
    paragraph(f"{len(scored)} of {len(assessment['candidates'])} archived cells passed the configured evidence gates. "
              f"Rank sensitivity covers {len(cases)} cases including the base weights. "
              f"The table shows the first eight cells. JSON and CSV include each assessed cell.")
    grid(("Rank", "Cell", "Score", "Demand", "Occup.", "Dist.", "Scarcity", "Trend", "Coverage", "Rank span"), (
        (row["rank"], row["cell_id"], formatted(row["score"], 3),
         *(formatted(value, 2) for value in row["components"].values()),
         f"{row['sensitivity']['best_rank']}-{row['sensitivity']['worst_rank']}")
        for row in scored[:8]), (11, 27, 18, 17, 17, 16, 17, 15, 18, 24))
    title("What drives the leading cells", 14)
    for row in scored[:3]:
        drivers = " | ".join(f"{item['explanation']} (+{item['contribution']:.3f})" for item in row["ranking_drivers"])
        paragraph(f"{row['cell_id']} | {row['evidence']['nearby_device_observed_days']:,} device-days. {drivers}.")
    base = cases[0]["weights"]
    paragraph("Weights  " + ", ".join(f"{key.replace('_', ' ')} {value:.0%}" for key, value in base.items()) + ".")
    gates = assessment["evidence_policy"]
    paragraph(f"Minimums are {gates['min_device_days']} device-days, {gates['min_sessions']} sessions and "
              f"{gates['min_nearby_sites']} nearby archived sites. Matched trend "
              f"{'is required' if gates['require_matched_trend'] else 'is optional when its weight is zero'}.")
    paragraph(report["limitations"][0] + " " + report["limitations"][1])

    pdf.add_page()
    title("Capacity scenarios")
    scenarios = report["scenarios"]
    assumed = scenarios[0]["capacity_assumptions"]
    observed = scenarios[0]["observed_baseline"]
    paragraph(f"Historical baseline {observed['year']} | {observed['sessions']:,} recorded sessions, "
              f"{formatted(observed['total_energy_kwh'], 0)} delivered kWh. The model assumes "
              f"{assumed['existing_ports']} existing ports, {assumed['open_hours_per_day']:g} open hours "
              f"per day, {assumed['delivered_power_kw_per_port']:g} delivered kW per port, "
              f"a {assumed['utilization_target']:.0%} utilization target and "
              f"{assumed['grid_to_vehicle_efficiency']:.0%} grid-to-vehicle efficiency.")
    reference = scenarios[0]["modeled_historical_demand_reference"]
    paragraph(f"With historic demand under these capacity assumptions, the model serves "
              f"{formatted(reference['served_sessions'], 0)} sessions and requires "
              f"{formatted(reference['required_ports'], 0)} ports.")
    for item in scenarios:
        if pdf.get_y() > 209:
            pdf.add_page()
        name, estimate = item["scenario"]["name"], item["estimate"]
        title(name, 13)
        stats = item["scenario"]
        rate = estimate["modeled_utilization"]
        utilization = "N/A" if rate is None else f"{100 * rate:.1f}%"
        paragraph(f"Demand x{stats['demand_multiplier']:g}, duration x{stats['duration_multiplier']:g}, "
                  f"energy per session x{stats['energy_multiplier']:g}, +{stats['added_ports']} ports. "
                  f"{formatted(estimate['served_sessions'], 0)} served of "
                  f"{formatted(estimate['estimated_demand_sessions'], 0)} expected sessions. "
                  f"Modeled utilization {utilization}. "
                  f"Required ports {formatted(estimate['required_ports'], 0)}. "
                  f"Port shortfall {formatted(estimate['additional_ports_required'], 0)}.")
        economics = item["economics"]
        if economics:
            currency = economics["currency"]
            payback = economics["simple_payback_years"]
            payback_sentence = (f"Simple payback is {formatted(payback, 2)} years." if payback is not None
                                else f"Simple payback is unavailable ({economics['payback_status'].replace('_', ' ')}).")
            paragraph(f"Modeled revenue {currency} {formatted(economics['revenue'], 0)}, operating margin "
                      f"{currency} {formatted(economics['operating_margin'], 0)}, installation "
                      f"{currency} {formatted(economics['added_port_installation_cost'], 0)}. {payback_sentence}")
        if item["sustainability"]:
            paragraph(f"Net avoided emissions {formatted(item['sustainability']['net_avoided_kg_co2e'], 0)} kg CO2e.")
        if item["uncertainty"]:
            bounds = item["uncertainty"]["metrics"]["required_ports"]
            paragraph(f"Stress cases span {formatted(bounds['min'], 0)} to {formatted(bounds['max'], 0)} "
                      f"required ports, with {bounds['unavailable_cases']} unavailable cases.")
    pdf.add_page()
    title("Assumptions and provenance")
    assumptions = scenarios[0]
    if assumptions["economics_assumptions"]:
        paragraph("Financial assumptions in " + assumptions["economics_assumptions"]["currency"] + "  " +
                  ", ".join(f"{key.replace('_', ' ')} {value:g}" for key, value in
                            assumptions["economics_assumptions"].items() if key != "currency") + ".")
    if assumptions["emissions_assumptions"]:
        paragraph("Emissions assumptions  " + ", ".join(f"{key.replace('_', ' ')} {value:g}" for key, value in
                                                         assumptions["emissions_assumptions"].items()) + ".")
    if assumptions["stress_assumptions"]:
        paragraph("Stress multipliers relative to each scenario  " +
                  ", ".join(f"{key} {low:g} to {high:g}" for key, (low, high) in
                            assumptions["stress_assumptions"].items()) + ".")
    title("Limitations", 14)
    for text in report["limitations"]:
        paragraph(text)
    title("Inputs", 14)
    for source in report["provenance"]:
        paragraph(source["path"] + (f" | SHA-256 {source['sha256']}" if source["sha256"] else ""))
    return pdf
