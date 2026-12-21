"""
Notati — branded HTML email template for support messages.
Used by the admin panel "Send email" feature.
"""
import logging
import threading
from django.conf import settings

log = logging.getLogger(__name__)

# ── Brand colours ─────────────────────────────────────────────────────────────
_BARK   = '#3D2B1F'
_WALNUT = '#6B5744'
_PAPER  = '#FBF7F3'
_CREAM  = '#EDE5DC'
_SAND   = '#B5A090'
_MUTED  = '#8A7A6F'


def _esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _build_html(to_name, subject, message):
    first = to_name.split()[0] if to_name else 'there'
    # Convert plain newlines → HTML line breaks
    body_html = message.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('\n', '<br/>')

    return f'''<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta http-equiv="X-UA-Compatible" content="IE=edge"/>
  <meta name="x-apple-disable-message-reformatting"/>
  <title>{subject}</title>
  <style>
    body,table,td,a{{-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%;}}
    table,td{{mso-table-lspace:0;mso-table-rspace:0;}}
    @media only screen and (max-width:620px){{
      .card{{padding:28px 20px!important;}}
    }}
  </style>
</head>
<body style="margin:0;padding:0;background:{_PAPER};-webkit-font-smoothing:antialiased;">

  <div style="display:none;max-height:0;overflow:hidden;mso-hide:all;">{subject}&#8203;&#847;&#847;&#847;</div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
         style="background:{_PAPER};padding:40px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
               style="max-width:600px;width:100%;">

          <!-- Logo -->
          <tr>
            <td align="center" style="padding:0 0 24px;">
              <span style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                           font-size:22px;font-weight:900;letter-spacing:-0.5px;color:{_BARK};">
                Notati
              </span>
            </td>
          </tr>

          <!-- Card -->
          <tr>
            <td class="card"
                style="background:#FFFFFF;border:1px solid rgba(181,160,144,0.40);
                       border-radius:20px;padding:40px 44px;">

              <!-- Subject / heading -->
              <h1 style="margin:0 0 24px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                          font-size:24px;font-weight:800;color:{_BARK};letter-spacing:-0.3px;line-height:1.2;">
                {subject}
              </h1>

              <!-- Greeting -->
              <p style="margin:0 0 16px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                         font-size:15px;color:#5C4A3A;line-height:1.7;">
                Hi {first},
              </p>

              <!-- Message body -->
              <p style="margin:0 0 28px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                         font-size:15px;color:#5C4A3A;line-height:1.8;">
                {body_html}
              </p>

              <!-- Divider -->
              <hr style="margin:0 0 20px;border:0;border-top:1px solid {_CREAM};" role="presentation"/>

              <!-- Sign-off -->
              <p style="margin:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                         font-size:15px;color:#5C4A3A;line-height:1.7;">
                Best,<br/>
                <strong style="color:{_BARK};">The Notati Team</strong>
              </p>

            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td align="center" style="padding:24px 0 0;">
              <p style="margin:0 0 4px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                         font-size:12px;color:{_MUTED};line-height:1.6;">
                Questions? Reply to this email or contact
                <a href="mailto:support@notati.app" style="color:{_MUTED};text-decoration:underline;">support@notati.app</a>
              </p>
              <p style="margin:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
                         font-size:12px;color:{_SAND};line-height:1.6;">
                &copy; 2025 Notati &middot; Bahrain
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>'''


def _send_async(payload):
    def _worker():
        try:
            import resend
            resend.api_key = getattr(settings, 'RESEND_API_KEY', '')
            if not resend.api_key:
                log.error('RESEND_API_KEY is not set — email not sent.')
                return
            resend.Emails.send(payload)
            log.info('Email sent to %s', payload.get('to'))
        except Exception as exc:
            log.exception('Failed to send email via Resend: %s', exc)
    threading.Thread(target=_worker, daemon=True).start()


def _build_alert_html(subject, message, url=None):
    body_html = message.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('\n', '<br/>')
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"
    button = ''
    if url:
        button = f'''
          <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:26px 0 0;">
            <tr><td align="center" bgcolor="{_WALNUT}" style="border-radius:999px;">
              <a href="{url}" target="_blank" style="display:inline-block;font-family:{font};font-size:15px;font-weight:700;color:{_PAPER};text-decoration:none;padding:13px 34px;border-radius:999px;">Open Notati &rarr;</a>
            </td></tr>
          </table>'''
    return f'''<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/><title>{subject}</title></head>
<body style="margin:0;padding:0;background:{_PAPER};-webkit-font-smoothing:antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%;">
        <tr><td align="center" style="padding:0 0 20px;">
          <span style="font-family:{font};font-size:20px;font-weight:900;color:{_BARK};">Notati</span>
          <span style="font-family:{font};font-size:11px;color:{_MUTED};display:block;margin-top:5px;letter-spacing:.1em;text-transform:uppercase;">Admin alert</span>
        </td></tr>
        <tr><td style="background:#FFFFFF;border:1px solid rgba(181,160,144,0.40);border-radius:20px;padding:32px 36px;">
          <h1 style="margin:0 0 20px;font-family:{font};font-size:22px;font-weight:800;color:{_BARK};line-height:1.25;">{subject}</h1>
          <p style="margin:0;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">{body_html}</p>
          {button}
        </td></tr>
        <tr><td align="center" style="padding:20px 0 0;">
          <p style="margin:0;font-family:{font};font-size:12px;color:{_MUTED};">Automated alert &middot; Notati &middot; Bahrain</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>'''


def _build_order_ready_html(to_name, chapters, url):
    """Customer email: payment confirmed, chapters unlocked, with a button through
    to the library. `chapters` is a list of human strings like
    'MGMT233 · Ch.4: Working Capital'."""
    first = _esc(to_name.split()[0]) if to_name else 'there'
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"
    n = len(chapters)
    count = f'{n} chapter{"s" if n != 1 else ""}'
    items_html = ''.join(
        f'<tr><td style="padding:11px 16px;border-bottom:1px solid {_CREAM};'
        f'font-family:{font};font-size:14px;color:#5C4A3A;">{_esc(c)}</td></tr>'
        for c in chapters
    )
    button = f'''
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:28px 0 4px;">
        <tr><td align="center" bgcolor="{_WALNUT}" style="border-radius:999px;">
          <a href="{url}" target="_blank" style="display:inline-block;font-family:{font};font-size:15px;font-weight:700;color:{_PAPER};text-decoration:none;padding:13px 34px;border-radius:999px;">Open my chapters &rarr;</a>
        </td></tr>
      </table>'''
    return f'''<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta name="x-apple-disable-message-reformatting"/>
  <title>Your chapters are unlocked</title>
</head>
<body style="margin:0;padding:0;background:{_PAPER};-webkit-font-smoothing:antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%;">
        <tr><td align="center" style="padding:0 0 24px;">
          <span style="font-family:{font};font-size:22px;font-weight:900;letter-spacing:-0.5px;color:{_BARK};">Notati</span>
        </td></tr>
        <tr><td style="background:#FFFFFF;border:1px solid rgba(181,160,144,0.40);border-radius:20px;padding:40px 44px;">
          <h1 style="margin:0 0 20px;font-family:{font};font-size:24px;font-weight:800;color:{_BARK};letter-spacing:-0.3px;line-height:1.2;">You're all set.</h1>
          <p style="margin:0 0 16px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.7;">Hi {first},</p>
          <p style="margin:0 0 22px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">
            Thank you for your purchase. Your payment is confirmed and {count} {"are" if n != 1 else "is"} now unlocked in your Notati library:
          </p>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};border:1px solid {_CREAM};border-radius:12px;margin:0 0 4px;">
            {items_html}
          </table>
          {button}
          <hr style="margin:28px 0 20px;border:0;border-top:1px solid {_CREAM};" role="presentation"/>
          <p style="margin:0 0 18px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">
            Once you've studied them, would you tell us how they went? One or two
            honest lines on your dashboard helps the next student decide — and tells
            us what to write next.
          </p>
          <p style="margin:0;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.7;">
            Happy studying,<br/><strong style="color:{_BARK};">The Notati Team</strong>
          </p>
        </td></tr>
        <tr><td align="center" style="padding:24px 0 0;">
          <p style="margin:0 0 4px;font-family:{font};font-size:12px;color:{_MUTED};line-height:1.6;">
            Questions? Reply to this email or contact
            <a href="mailto:support@notati.app" style="color:{_MUTED};text-decoration:underline;">support@notati.app</a>
          </p>
          <p style="margin:0;font-family:{font};font-size:12px;color:{_SAND};line-height:1.6;">&copy; 2025 Notati &middot; Bahrain</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>'''


def send_order_paid_email(order):
    """Tell the student their payment is confirmed and their chapters are unlocked.
    Best-effort; never blocks the admin's mark-as-paid action."""
    user = getattr(order, 'user', None)
    if not user or not user.email:
        return
    url = getattr(settings, 'SITE_URL', '') or 'https://notati.app'
    chapters = []
    for it in order.items.all():
        prefix = f'{it.course_name} · ' if it.course_name else ''
        chapters.append(f'{prefix}Ch.{it.chapter_number}: {it.chapter_title}')
    _send_async({
        'from': 'Notati <support@notati.app>',
        'to': [user.email],
        'subject': 'Your chapters are unlocked',
        'html': _build_order_ready_html(user.name, chapters, url),
    })


def _build_chapter_updated_html(to_name, chapter_label, url):
    """Customer email: a chapter they own has a newer version; nudge them to it."""
    first = _esc(to_name.split()[0]) if to_name else 'there'
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"
    chapter = _esc(chapter_label)
    button = f'''
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:26px 0 4px;">
        <tr><td align="center" bgcolor="{_WALNUT}" style="border-radius:999px;">
          <a href="{url}" target="_blank" style="display:inline-block;font-family:{font};font-size:15px;font-weight:700;color:{_PAPER};text-decoration:none;padding:13px 34px;border-radius:999px;">Open my chapters &rarr;</a>
        </td></tr>
      </table>'''
    return f'''<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta name="x-apple-disable-message-reformatting"/>
  <title>A chapter you own was updated</title>
</head>
<body style="margin:0;padding:0;background:{_PAPER};-webkit-font-smoothing:antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%;">
        <tr><td align="center" style="padding:0 0 24px;">
          <span style="font-family:{font};font-size:22px;font-weight:900;letter-spacing:-0.5px;color:{_BARK};">Notati</span>
        </td></tr>
        <tr><td style="background:#FFFFFF;border:1px solid rgba(181,160,144,0.40);border-radius:20px;padding:40px 44px;">
          <h1 style="margin:0 0 20px;font-family:{font};font-size:24px;font-weight:800;color:{_BARK};letter-spacing:-0.3px;line-height:1.2;">We've updated one of your chapters.</h1>
          <p style="margin:0 0 16px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.7;">Hi {first},</p>
          <p style="margin:0 0 18px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">
            We've just published an updated version of a chapter you own:
          </p>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};border:1px solid {_CREAM};border-radius:12px;margin:0 0 18px;">
            <tr><td style="padding:13px 16px;font-family:{font};font-size:15px;font-weight:700;color:{_BARK};">{chapter}</td></tr>
          </table>
          <p style="margin:0;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">
            We recommend opening it again and revising from the latest version - it's already waiting in your library.
          </p>
          {button}
          <hr style="margin:28px 0 20px;border:0;border-top:1px solid {_CREAM};" role="presentation"/>
          <p style="margin:0 0 18px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;">
            Once you've studied them, would you tell us how they went? One or two
            honest lines on your dashboard helps the next student decide — and tells
            us what to write next.
          </p>
          <p style="margin:0;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.7;">
            Happy studying,<br/><strong style="color:{_BARK};">The Notati Team</strong>
          </p>
        </td></tr>
        <tr><td align="center" style="padding:24px 0 0;">
          <p style="margin:0 0 4px;font-family:{font};font-size:12px;color:{_MUTED};line-height:1.6;">
            Questions? Reply to this email or contact
            <a href="mailto:support@notati.app" style="color:{_MUTED};text-decoration:underline;">support@notati.app</a>
          </p>
          <p style="margin:0;font-family:{font};font-size:12px;color:{_SAND};line-height:1.6;">&copy; 2025 Notati &middot; Bahrain</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>'''


def send_chapter_updated_email(user, note):
    """Tell a student who owns this chapter that we've published an updated version.
    Best-effort; never blocks the admin's notify action."""
    if not user or not user.email:
        return
    url = getattr(settings, 'SITE_URL', '') or 'https://notati.app'
    course = note.course.name if getattr(note, 'course', None) else ''
    prefix = f'{course} · ' if course else ''
    label = f'{prefix}Chapter {note.chapter_number}: {note.chapter_title}'
    _send_async({
        'from': 'Notati <support@notati.app>',
        'to': [user.email],
        'subject': 'A chapter you own was updated',
        'html': _build_chapter_updated_html(user.name, label, url),
    })


def send_admin_alert(subject, message):
    """Notify the site admin (ADMIN_ALERT_EMAIL) of student activity —
    a new order, upload, or review. Best-effort; never blocks the student."""
    to = getattr(settings, 'ADMIN_ALERT_EMAIL', '') or 'support@notati.app'
    url = getattr(settings, 'SITE_URL', '') or 'https://notati.app'
    _send_async({
        'from': 'Notati <support@notati.app>',
        'to': [to],
        'subject': subject,
        'html': _build_alert_html(subject, message, url),
    })


def send_support_email(to_email, to_name, subject, message):
    _send_async({
        'from': 'Notati <support@notati.app>',
        'to': [to_email],
        'subject': subject,
        'html': _build_html(to_name, subject, message),
    })


def send_code_email(to_user, code, purpose):
    """Send a one-time verification / reset code to the user."""
    if purpose == 'activate':
        subject = 'Your Notati verification code'
        message = (f'Your verification code is:\n\n{code}\n\n'
                   'Enter it on the site to activate your account. '
                   'This code expires in 5 minutes.')
    else:
        subject = 'Your Notati password reset code'
        message = (f'Use this code to reset your Notati password:\n\n{code}\n\n'
                   "It expires in 5 minutes. If you didn't request this, ignore this email.")

    # In environments without Resend configured (e.g. local dev), log the code
    # so the flow can still be tested. In production (key set) the code is never logged.
    if not getattr(settings, 'RESEND_API_KEY', ''):
        log.warning('No RESEND_API_KEY — %s code for %s: %s', purpose, to_user.email, code)

    _send_async({
        'from': 'Notati <support@notati.app>',
        'to': [to_user.email],
        'subject': subject,
        'html': _build_html(to_user.name, subject, message),
    })


# ── Campaign emails ───────────────────────────────────────────────────────────

def winback_subject(segment, course, percent):
    """The subject line. Naming the course they looked at beats any slogan."""
    if segment == 'previewed' and course:
        return f'{percent}% off your {course} notes'
    return f'{percent}% off your first Notati notes'


def offer_subject(kind, segment, course, detail, percent):
    """The subject line of one campaign's email."""
    if kind == 'lapsed':
        return f'Welcome back: {percent}% off your notes this semester'
    if kind == 'finish' and course:
        return f'{percent}% off the rest of {course}'
    if kind == 'loyal':
        return f'A thank-you from Notati: {percent}% off'
    if kind == 'reviewer':
        return f'Thank you for your review: {percent}% off'
    if kind == 'semester':
        return f'New semester: {percent}% off your notes'
    if kind == 'finals' and course:
        return f'Complete your {course} notes before the exam: {percent}% off'
    if kind == 'midterms' and course:
        return f'Complete your {course} notes before the midterm: {percent}% off'
    return winback_subject(segment, course, percent)


def _offer_opening(kind, segment, course, detail, percent):
    """The paragraph that says why this student is hearing from us."""
    c = f'<strong style="color:{_BARK};">{_esc(course)}</strong>' if course else ''
    if kind == 'lapsed':
        used = f'You used Notati for {c} before. ' if c else 'You have used Notati notes before. '
        return (used + 'The notes for this semester are up, and here is '
                f'{percent}% off your next order.')
    if kind == 'finish':
        have, _, total = (detail or '').partition(' of ')
        if c and have and total:
            return (f'You have {_esc(have)} of the {_esc(total)} chapters of {c}. '
                    f'Here is {percent}% off to get the rest before your exams.')
        return f'Here is {percent}% off the chapters you do not have yet, before your exams.'
    if kind == 'loyal':
        return ('You are one of the students who keep coming back to Notati, and we wanted '
                f'to say thank you. Here is {percent}% off your next order.')
    if kind == 'reviewer':
        return ('Thank you for taking the time to write a review. It helps other students '
                'decide, and it helps us make better notes. Here is '
                f'{percent}% off your next order.')
    if kind in ('finals', 'midterms'):
        have, _, total = (detail or '').partition(' of ')
        owns = (f'You have {_esc(have)} of the {_esc(total)} chapters of {c}. '
                if c and have and total else '')
        exam = 'final exam' if kind == 'finals' else 'midterm'
        return (f'Your {exam} is coming up. ' + owns +
                f'Here is {percent}% off to complete the set before the exam. '
                'The code works until the end of your exam day.')
    if kind == 'semester':
        return ('A new semester has started and the notes are ready. Here is '
                f'{percent}% off your next order, so you start the semester prepared.')
    # The win-back: two openings — a student who has read something, and a
    # student who signed up and never opened a page.
    if segment == 'previewed' and course:
        return (f'You had a look at our {c} notes a little while ago. If they would help '
                f'you with your exams, here is {percent}% off your first order.')
    if segment == 'previewed':
        return ('You had a look at our notes a little while ago. If they would help '
                f'you with your exams, here is {percent}% off your first order.')
    return ('You signed up to Notati but have not opened any notes yet. Every course '
            'has free chapters you can read right now, so you can see whether our '
            f'notes suit you first. When you want the rest, here is {percent}% off '
            'your first order.')


_OFFER_HEADING = {
    'lapsed':   'Welcome back',
    'finish':   'Finish your course',
    'loyal':    'Thank you',
    'reviewer': 'Thank you for your review',
    'semester': 'A new semester',
    'finals':   'Complete the set',
    'midterms': 'Complete the set',
}


def build_winback_html(to_name, segment, course, code, percent, until_text,
                       shop_url, unsubscribe_url):
    """The win-back email (students who never bought)."""
    return build_offer_html('winback', to_name, segment, course, '', code, percent,
                            until_text, shop_url, unsubscribe_url)


def build_offer_html(kind, to_name, segment, course, detail, code, percent, until_text,
                     shop_url, unsubscribe_url):
    """A campaign email: why they are hearing from us, their own code, and a
    way in. Every campaign shares the layout; only the heading and the
    opening paragraph differ."""
    first = _esc(to_name.split()[0]) if to_name else 'there'
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif"
    p = f'margin:0 0 16px;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.8;'
    opening = _offer_opening(kind, segment, course, detail, percent)
    heading = _OFFER_HEADING.get(kind, f'{percent}% off, just for you')
    if kind in _OFFER_HEADING:
        heading = f'{heading}: {percent}% off'
    return f'''<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta name="x-apple-disable-message-reformatting"/>
  <title>{_esc(heading)}</title>
</head>
<body style="margin:0;padding:0;background:{_PAPER};-webkit-font-smoothing:antialiased;">
  <div style="display:none;max-height:0;overflow:hidden;mso-hide:all;">Your own code, valid until {_esc(until_text)}.&#8203;&#847;&#847;&#847;</div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_PAPER};padding:40px 16px;">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;width:100%;">
        <tr><td align="center" style="padding:0 0 24px;">
          <span style="font-family:{font};font-size:22px;font-weight:900;letter-spacing:-0.5px;color:{_BARK};">Notati</span>
        </td></tr>
        <tr><td style="background:#FFFFFF;border:1px solid rgba(181,160,144,0.40);border-radius:20px;padding:40px 44px;">
          <h1 style="margin:0 0 20px;font-family:{font};font-size:24px;font-weight:800;color:{_BARK};letter-spacing:-0.3px;line-height:1.2;">{_esc(heading)}</h1>
          <p style="{p}">Hi {first},</p>
          <p style="{p}margin-bottom:24px;">{opening}</p>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
                 style="background:{_PAPER};border:1px dashed {_SAND};border-radius:14px;margin:0 0 8px;">
            <tr><td align="center" style="padding:20px 16px 6px;font-family:{font};font-size:12px;font-weight:700;letter-spacing:.12em;color:{_MUTED};">YOUR CODE</td></tr>
            <tr><td align="center" style="padding:0 16px 8px;font-family:'SFMono-Regular',Menlo,Consolas,monospace;font-size:28px;font-weight:800;letter-spacing:.08em;color:{_BARK};">{_esc(code)}</td></tr>
            <tr><td align="center" style="padding:0 16px 20px;font-family:{font};font-size:13px;color:{_MUTED};line-height:1.6;">{percent}% off &middot; valid until {_esc(until_text)} &middot; for your account only</td></tr>
          </table>
          <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0 8px;">
            <tr><td align="center" bgcolor="{_WALNUT}" style="border-radius:999px;">
              <a href="{shop_url}" target="_blank" style="display:inline-block;font-family:{font};font-size:15px;font-weight:700;color:{_PAPER};text-decoration:none;padding:13px 34px;border-radius:999px;">Browse the notes &rarr;</a>
            </td></tr>
          </table>
          <p style="margin:0 0 22px;font-family:{font};font-size:13px;color:{_MUTED};line-height:1.7;">
            Opening the site from this button fills in your code at checkout. Or add the chapters you want to your bag and type it in yourself.
          </p>
          <hr style="margin:0 0 20px;border:0;border-top:1px solid {_CREAM};" role="presentation"/>
          <p style="margin:0;font-family:{font};font-size:15px;color:#5C4A3A;line-height:1.7;">
            Good luck with your exams,<br/><strong style="color:{_BARK};">The Notati Team</strong>
          </p>
        </td></tr>
        <tr><td align="center" style="padding:24px 0 0;">
          <p style="margin:0 0 4px;font-family:{font};font-size:12px;color:{_MUTED};line-height:1.6;">
            You are receiving this because you have a Notati account.
            <a href="{unsubscribe_url}" style="color:{_MUTED};text-decoration:underline;">Stop sending me offers</a>
          </p>
          <p style="margin:0;font-family:{font};font-size:12px;color:{_SAND};line-height:1.6;">&copy; Notati &middot; Bahrain</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>'''


def send_campaign_batch(messages):
    """Send campaign emails and report on each one.

    `messages` is a list of {'to', 'subject', 'html', 'unsubscribe_url'}.
    Returns a list of error strings in the same order — '' for one that went.

    Unlike the other senders this one waits for an answer, because a campaign
    has to know who it reached: a student whose email failed can be sent it
    again without mailing everyone twice. It goes through Resend's batch
    endpoint, up to 100 messages per call, so 60 students cost one request
    instead of 60 that would run into the per-second sending limit."""
    if not messages:
        return []
    if not getattr(settings, 'RESEND_API_KEY', ''):
        return ['Email is not configured on the server (RESEND_API_KEY).'] * len(messages)
    try:
        import resend
    except Exception as exc:                               # pragma: no cover
        return [f'Email library missing: {exc}'] * len(messages)
    resend.api_key = settings.RESEND_API_KEY
    results = []
    for start in range(0, len(messages), 100):
        chunk = messages[start:start + 100]
        payload = [{
            'from': 'Notati <support@notati.app>',
            'to': [m['to']],
            'subject': m['subject'],
            'html': m['html'],
            # Lets Gmail and Apple Mail show their own unsubscribe button, and
            # keeps the mail out of spam folders.
            'headers': {
                'List-Unsubscribe': f"<{m['unsubscribe_url']}>",
                'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
            },
        } for m in chunk]
        try:
            resend.Batch.send(payload)
            results.extend([''] * len(chunk))
        except Exception as exc:
            log.exception('Campaign batch failed: %s', exc)
            results.extend([str(exc)[:290] or exc.__class__.__name__] * len(chunk))
    return results
