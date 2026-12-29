"""Notification tool — Windows toast notifications."""

from typing import Annotated

from pydantic import Field
from winaloftlive import notifications


def register(toolbox, *, get_desktop):
    @toolbox.tool(
        name="Notification",
        description='Show a Windows toast with a title and message. app_id optionally names the AppUserModelID the toast is attributed to; without it the toast shows as Windows PowerShell. Keep these rare, they interrupt the user.',
    )
    def notification_tool(
        title: Annotated[
            str,
            Field(description="The title/heading of the toast notification."),
        ],
        message: Annotated[
            str,
            Field(description="The body text of the toast notification displayed below the title."),
        ],
        app_id: Annotated[
            str | None,
            Field(
                description="Optional AppUserModelID of an app in the Start menu; the notification is attributed to that app. Use the AppID column from Get-StartApps, not the app's display name. Omit it to send the notification as Windows PowerShell.",
            ),
        ] = None,
    ) -> str:
        try:
            return notifications.send_notification(title, message, app_id)
        except Exception:
            raise
