"""Win-back campaign: students who signed up and never bought.

Who is in it, the personal codes, the emails and what they earned. Kept out of
views.py so the rules for "who gets marketing mail" live in one place.

The audience is everyone active, not an admin, who has neither a paid order
nor a paid chapter unlocked by hand (a manual unlock is a sale too), who has
not asked to stop receiving offers, and who has not been in an earlier
win-back campaign — so nobody is offered twice. They split three ways:

  cancelled  an order of theirs was cancelled: the warmest lead, contacted by
             the admin on WhatsApp rather than by email
  previewed  opened a free chapter or a sample: the email names the course
  cold       never opened anything: the email points at the free chapters
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from .models import (Access, Campaign, CampaignRecipient, DiscountCode, DownloadLog,
                     Order, User)

WINBACK_PERCENT = 20
WINBACK_DAYS = 10
_CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'   # no 0/O, 1/I/L to misread
_UNSUB_SALT = 'notati.unsubscribe'


# ── Audience ──────────────────────────────────────────────────────────────────

def _exclude_buyers(qs):
    """Drop every student who has bought something, either way."""
    return (qs.exclude(pk__in=Order.objects.filter(status='paid').values('user_id'))
              .exclude(pk__in=Access.objects.filter(note__price__gt=0).values('user_id')))


def _courses_looked_at(user_ids):
    """{user id: the course they opened or sampled most}."""
    best = {}
    rows = (DownloadLog.objects.filter(user_id__in=user_ids, note__isnull=False)
            .values('user_id', 'note__course__name')
            .annotate(n=Count('id')).order_by('user_id', '-n'))
    for r in rows:
        best.setdefault(r['user_id'], r['note__course__name'])
    return best


def winback_audience():
    """The students a new win-back campaign would reach, as a list of
    {'user', 'segment', 'course'} — warmest first."""
    already = CampaignRecipient.objects.filter(
        campaign__kind=Campaign.WINBACK).values('user_id')
    students = list(_exclude_buyers(
        User.objects.filter(is_active=True, marketing_opt_out=False)
        .exclude(role='admin').exclude(email='').exclude(pk__in=already)
    ).order_by('name'))
    ids = [u.pk for u in students]
    cancelled = set(Order.objects.filter(user_id__in=ids, status='cancelled')
                    .values_list('user_id', flat=True))
    looked = _courses_looked_at(ids)
    rank = {CampaignRecipient.CANCELLED: 0, CampaignRecipient.PREVIEWED: 1,
            CampaignRecipient.COLD: 2}
    out = []
    for u in students:
        if u.pk in cancelled:
            segment = CampaignRecipient.CANCELLED
        elif u.pk in looked:
            segment = CampaignRecipient.PREVIEWED
        else:
            segment = CampaignRecipient.COLD
        out.append({'user': u, 'segment': segment, 'course': looked.get(u.pk, '')})
    out.sort(key=lambda r: rank[r['segment']])
    return out


def opted_out_count():
    return User.objects.filter(is_active=True, marketing_opt_out=True).exclude(role='admin').count()


# ── Making it ─────────────────────────────────────────────────────────────────

def _new_codes(n):
    """n fresh codes, none already in use — checked in one query, not n."""
    codes = set()
    while len(codes) < n:
        batch = {'HELLO-' + ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(5))
                 for _ in range(n - len(codes))}
        taken = set(DiscountCode.objects.filter(code__in=batch).values_list('code', flat=True))
        codes |= batch - taken
    return list(codes)[:n]


def winback_valid_until(now=None):
    """The end of the tenth day from today, Bahrain time — 'valid until 28
    December' then means the whole of the 28th."""
    local = timezone.localtime(now or timezone.now())
    end = (local + timedelta(days=WINBACK_DAYS)).replace(hour=23, minute=59, second=59,
                                                          microsecond=0)
    return end


def until_text(dt):
    local = timezone.localtime(dt)
    return f'{local.day} {local:%B}'


@transaction.atomic
def create_winback(admin):
    """Make the campaign and a code for every student in the audience.
    Returns the campaign, or None if there is nobody left to reach.

    Everything is written in bulk — a handful of queries whatever the size of
    the audience. Made one row at a time it took over two hundred round trips
    to the database, longer than the server lets a request run, and the first
    real send was cut off and rolled back."""
    audience = winback_audience()
    if not audience:
        return None
    valid_until = winback_valid_until()
    campaign = Campaign.objects.create(kind=Campaign.WINBACK, percent=WINBACK_PERCENT,
                                       valid_until=valid_until, created_by=admin)
    codes = DiscountCode.objects.bulk_create([
        DiscountCode(code=code, kind=DiscountCode.PERCENT, percent=WINBACK_PERCENT,
                     allowed_emails=[row['user'].email.strip().lower()], max_uses=1,
                     valid_until=valid_until, active=True)
        for code, row in zip(_new_codes(len(audience)), audience)
    ])
    CampaignRecipient.objects.bulk_create([
        CampaignRecipient(campaign=campaign, user=row['user'], segment=row['segment'],
                          course=row['course'], code=code)
        for row, code in zip(audience, codes)
    ])
    return campaign


# ── Sending it ────────────────────────────────────────────────────────────────

def unsubscribe_token(user):
    return signing.Signer(salt=_UNSUB_SALT).sign(str(user.pk))


def user_from_unsubscribe_token(token):
    try:
        pk = signing.Signer(salt=_UNSUB_SALT).unsign(token or '')
    except signing.BadSignature:
        return None
    return User.objects.filter(pk=pk).first()


def _api_root():
    return (getattr(settings, 'API_PUBLIC_URL', '') or 'https://api.notati.app/api').rstrip('/')


def _site_root():
    return (getattr(settings, 'SITE_URL', '') or 'https://notati.app').rstrip('/')


def email_for(recipient):
    """The subject and HTML one recipient gets."""
    from . import emails
    c = recipient.campaign
    unsubscribe = f'{_api_root()}/unsubscribe/?t={unsubscribe_token(recipient.user)}'
    code = recipient.code.code if recipient.code else ''
    return {
        'to': recipient.user.email,
        'subject': emails.winback_subject(recipient.segment, recipient.course, c.percent),
        'html': emails.build_winback_html(
            recipient.user.name, recipient.segment, recipient.course, code, c.percent,
            until_text(c.valid_until), f'{_site_root()}/?code={code}', unsubscribe),
        'unsubscribe_url': unsubscribe,
    }


def send_pending(campaign):
    """Email every recipient who should get one and has not yet — so it is
    safe to call again after a failure: nobody is mailed twice. Students with
    a cancelled order are left for WhatsApp, as are any who opted out since."""
    from . import emails
    todo = list(campaign.recipients.select_related('user', 'code', 'campaign')
                .filter(emailed_at__isnull=True, user__marketing_opt_out=False)
                .exclude(segment=CampaignRecipient.CANCELLED))
    errors = emails.send_campaign_batch([email_for(r) for r in todo])
    now = timezone.now()
    sent = 0
    for r, err in zip(todo, errors):
        if err:
            r.email_error = err[:300]
        else:
            r.emailed_at, r.email_error = now, ''
            sent += 1
    # One write for the lot, not one per student.
    CampaignRecipient.objects.bulk_update(todo, ['emailed_at', 'email_error'])
    return {'sent': sent, 'failed': len(todo) - sent}


# ── What it earned ────────────────────────────────────────────────────────────

def stats(campaign):
    recips = campaign.recipients.all()
    emailable = recips.exclude(segment=CampaignRecipient.CANCELLED)
    paid = Order.objects.filter(status='paid',
                                redemptions__code__campaign_recipient__campaign=campaign).distinct()
    pending = Order.objects.filter(status='pending',
                                   redemptions__code__campaign_recipient__campaign=campaign).distinct()
    return {
        'recipients': recips.count(),
        'emailed': emailable.filter(emailed_at__isnull=False).count(),
        'not_emailed': emailable.filter(emailed_at__isnull=True,
                                        user__marketing_opt_out=False).count(),
        'whatsapp': recips.filter(segment=CampaignRecipient.CANCELLED).count(),
        'buyers': paid.values('user_id').distinct().count(),
        'revenue': f"{paid.aggregate(t=Sum('total'))['t'] or 0:.3f}",
        'orders_pending': pending.count(),
        'unsubscribed': recips.filter(user__marketing_opt_out=True).count(),
    }
