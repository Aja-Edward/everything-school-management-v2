"""
A platform admin writing straight to a school's owner or to a marketer from
the platform admin page (the envelope button beside each row).

The message goes out through the platform Brevo account, the same one that
sends sign-up verification, so a reply lands in that account's inbox.

The email is laid out in the Nuventa Cloud brand: the navy and royal blue of
the logo, the logo itself, and the "Smarter schools - Better management -
Brighter futures" line from its ring. It is built from tables with inline
styles, which is what Gmail, Outlook and phone mail apps render reliably.
"""
import logging
from datetime import date
from html import escape

from django.conf import settings
from rest_framework import serializers, status
from rest_framework.response import Response

logger = logging.getLogger(__name__)

# From the logo: deep navy, royal blue, and the silver of its ring.
NAVY = '#0B1F4D'
ROYAL = '#1D4ED8'
SILVER = '#C7CDD6'
INK = '#1F2937'
BODY = '#374151'
MUTED = '#6B7280'
PAGE = '#EEF2F7'
FONT = "'Segoe UI', Helvetica, Arial, sans-serif"


class PlatformMessageSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    message = serializers.CharField(max_length=10000)

    def validate_subject(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Write a subject.")
        return value

    def validate_message(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Write a message.")
        return value


def _site_url():
    # The logo has to load in the recipient's mail app, so it always comes
    # from the public site, never FRONTEND_URL (localhost in development).
    # The www host serves it directly; the bare domain answers with a
    # redirect that some mail apps do not follow for images.
    return getattr(settings, 'PUBLIC_SITE_URL', 'https://www.nuventacloud.com').rstrip('/')


def _paragraphs(message):
    """The admin's plain text, escaped, with its paragraphs and line breaks kept."""
    paragraphs = [p.strip() for p in message.replace('\r\n', '\n').split('\n\n') if p.strip()]
    return ''.join(
        f'<p style="margin: 0 0 16px; font-family: {FONT}; font-size: 15px; '
        f'line-height: 1.7; color: {BODY};">{escape(p).replace(chr(10), "<br>")}</p>'
        for p in paragraphs)


def message_html(name, subject, message, sender_name=''):
    """The full branded email for one platform message."""
    site = _site_url()
    site_label = site.split('://', 1)[-1]
    logo = f'{site}/images/nuventa-logo.png'
    preheader = escape(' '.join(message.split())[:110])
    greeting = (
        f'<p style="margin: 0 0 18px; font-family: {FONT}; font-size: 15px; '
        f'line-height: 1.7; color: {INK};">Dear {escape(name)},</p>') if name else ''
    signer = escape(sender_name) if sender_name else 'The Nuventa Cloud Team'
    signer_title = 'Nuventa Cloud' if sender_name else ''

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{escape(subject)}</title>
</head>
<body style="margin: 0; padding: 0; background-color: {PAGE};">
<div style="display: none; max-height: 0; overflow: hidden; opacity: 0; color: {PAGE};">{preheader}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PAGE}" style="background-color: {PAGE};">
  <tr>
    <td align="center" style="padding: 32px 12px;">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width: 100%; max-width: 600px;">

        <!-- Header -->
        <tr>
          <td bgcolor="{NAVY}" style="background-color: {NAVY}; background-image: linear-gradient(135deg, {NAVY} 0%, #12307A 55%, {ROYAL} 100%); border-radius: 14px 14px 0 0; padding: 28px 32px;">
            <table role="presentation" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td valign="middle" style="padding-right: 14px;">
                  <img src="{logo}" width="56" height="56" alt="Nuventa Cloud"
                       style="display: block; width: 56px; height: 56px; border: 0; border-radius: 50%; background-color: #ffffff;">
                </td>
                <td valign="middle">
                  <p style="margin: 0; font-family: {FONT}; font-size: 20px; font-weight: 700; letter-spacing: 3px; color: #ffffff;">NUVENTA CLOUD</p>
                  <p style="margin: 4px 0 0; font-family: {FONT}; font-size: 11px; letter-spacing: 1.5px; text-transform: uppercase; color: {SILVER};">Smarter schools &middot; Better management &middot; Brighter futures</p>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td height="4" bgcolor="{ROYAL}" style="height: 4px; line-height: 4px; font-size: 0; background-color: {ROYAL}; background-image: linear-gradient(90deg, {ROYAL}, {SILVER});">&nbsp;</td>
        </tr>

        <!-- Message -->
        <tr>
          <td bgcolor="#ffffff" style="background-color: #ffffff; padding: 36px 32px 8px;">
            <h1 style="margin: 0 0 22px; font-family: {FONT}; font-size: 22px; line-height: 1.35; font-weight: 700; color: {NAVY};">{escape(subject)}</h1>
            {greeting}
            {_paragraphs(message)}
          </td>
        </tr>

        <!-- Signature -->
        <tr>
          <td bgcolor="#ffffff" style="background-color: #ffffff; padding: 8px 32px 32px;">
            <p style="margin: 0 0 4px; font-family: {FONT}; font-size: 15px; color: {BODY};">Kind regards,</p>
            <p style="margin: 0; font-family: {FONT}; font-size: 15px; font-weight: 700; color: {INK};">{signer}</p>
            {f'<p style="margin: 2px 0 0; font-family: {FONT}; font-size: 13px; color: {MUTED};">{signer_title}</p>' if signer_title else ''}
          </td>
        </tr>

        <!-- Help line -->
        <tr>
          <td bgcolor="#F8FAFC" style="background-color: #F8FAFC; border-top: 1px solid #E5E7EB; border-radius: 0 0 14px 14px; padding: 18px 32px;">
            <p style="margin: 0; font-family: {FONT}; font-size: 13px; line-height: 1.6; color: {MUTED};">
              Questions? Simply reply to this email and our team will get back to you.
            </p>
          </td>
        </tr>

        <!-- Footer -->
        <tr>
          <td align="center" style="padding: 24px 24px 8px;">
            <p style="margin: 0 0 6px; font-family: {FONT}; font-size: 13px; font-weight: 700; letter-spacing: 1px; color: {NAVY};">NUVENTA CLOUD</p>
            <p style="margin: 0 0 6px; font-family: {FONT}; font-size: 12px; line-height: 1.6; color: {MUTED};">
              Cloud school management for nursery, primary and secondary schools.
            </p>
            <p style="margin: 0 0 14px; font-family: {FONT}; font-size: 12px;">
              <a href="{site}" style="color: {ROYAL}; text-decoration: none; font-weight: 600;">{escape(site_label)}</a>
            </p>
            <p style="margin: 0; font-family: {FONT}; font-size: 11px; color: #9CA3AF;">
              &copy; {date.today().year} Nuventa Cloud. All rights reserved.
            </p>
          </td>
        </tr>

      </table>
    </td>
  </tr>
</table>
</body>
</html>"""


def send_platform_message(request, to_email, name, what):
    """
    Validate the subject and message in request.data and email them to
    to_email. `what` names the recipient in the admin's log line.
    Returns the Response the view should give.
    """
    from utils.email import send_email_via_brevo

    if not to_email:
        return Response({'detail': 'There is no email address to send to.'},
                        status=status.HTTP_400_BAD_REQUEST)
    serializer = PlatformMessageSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    subject = serializer.validated_data['subject']
    sender = request.user
    sender_name = f'{sender.first_name} {sender.last_name}'.strip()
    html = message_html(name, subject, serializer.validated_data['message'], sender_name)

    try:
        status_code, _ = send_email_via_brevo(subject, html, to_email)
    except Exception:
        logger.exception('Platform message to %s could not be sent', what)
        status_code = None
    if status_code not in (200, 201):
        logger.warning('Platform message to %s not sent: %s', what, status_code)
        return Response({'detail': 'The email could not be sent. Try again in a few minutes.'},
                        status=status.HTTP_502_BAD_GATEWAY)

    logger.info('User %s emailed %s: %r', request.user.pk, what, subject)
    return Response({'sent': True, 'to': to_email})
