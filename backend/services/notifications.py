def build_missing_user_message(target_date: str, timezone_name: str) -> str:
    return (
        f"You have not filled Daily Resource Planning for {target_date}. "
        f"Please submit before 10:00 PM ({timezone_name})."
    )


def build_teamlead_escalation_message(pod_name: str, target_date: str, missing_lines: list[str], timezone_name: str) -> str:
    return (
        "Hello Team Lead,\n\n"
        f"The following team members from {pod_name} have not filled Daily Resource Planning for {target_date} (as of 10:00 PM {timezone_name}):\n\n"
        f"{chr(10).join(missing_lines)}\n\n"
        "Please follow up with the team.\n\n"
        "Regards,\n"
        "Daily Tracker Bot"
    )
