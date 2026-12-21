"""Campaigns: ready-made offers, each aimed at a group of students that is
worked out from the live data at the moment it is looked at or sent.

Every campaign in TEMPLATES says who it is for (its audience function), the
offer it starts with (percent off, days valid — both changeable before
sending) and the email it sends. The admin can narrow any of them by
university year and by college, and can leave out students who already had
the same campaign. Nothing is fixed in advance: if 67 students have never
bought today and 55 next week, the campaign reaches 55.

Who never gets marketing mail, whatever the campaign: admins, inactive
accounts, and students who asked to stop receiving offers.

The win-back campaign (never bought) splits its students three ways:

  cancelled  an order of theirs was cancelled: the warmest lead, contacted by
             the admin on WhatsApp rather than by email
  previewed  opened a free chapter or a sample: the email names the course
  cold       never opened anything: the email points at the free chapters

The others have one group each ('main').
"""
import re
import secrets
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from .models import (Access, Campaign, CampaignRecipient, Course, DiscountCode, DownloadLog,
                     Note, Order, Semester, Testimonial, User)

_CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'   # no 0/O, 1/I/L to misread
_UNSUB_SALT = 'notati.unsubscribe'
LOYAL_MIN_ORDERS = 3
YEARS = (1, 2, 3, 4)


# ── Who students are ──────────────────────────────────────────────────────────

def _students():
    """Everyone marketing mail may go to."""
    return (User.objects.filter(is_active=True, marketing_opt_out=False)
            .exclude(role='admin').exclude(email=''))


def _paid_access():
    return Access.objects.filter(note__price__gt=0)


def _exclude_buyers(qs):
    """Drop everyone who has bought something, either way — a paid order or a
    paid chapter unlocked by hand (a manual unlock is a sale too)."""
    return (qs.exclude(pk__in=Order.objects.filter(status='paid').values('user_id'))
              .exclude(pk__in=_paid_access().values('user_id')))


def _top_by(rows):
    """{user id: the value seen most} from (user id, value, count) rows."""
    best = {}
    for uid, value, n in rows:
        if uid not in best or n > best[uid][1]:
            best[uid] = (value, n)
    return {uid: v for uid, (v, _) in best.items()}


def _courses_looked_at(user_ids):
    """{user id: the course they opened or sampled most}."""
    return _top_by(DownloadLog.objects.filter(user_id__in=user_ids, note__isnull=False)
                   .values('user_id', 'note__course__name').annotate(n=Count('id'))
                   .values_list('user_id', 'note__course__name', 'n'))


def _courses_bought(user_ids):
    """{user id: the course they own the most paid chapters of}."""
    return _top_by(_paid_access().filter(user_id__in=user_ids)
                   .values('user_id', 'note__course__name').annotate(n=Count('id'))
                   .values_list('user_id', 'note__course__name', 'n'))


_LEVEL = re.compile(r'[A-Za-z]{2,}\s*(\d)\d{2}')


def course_level(name):
    """The year a course is taken in, read off its code: ITNE110 is a first-
    year course, ITIS213 second, ITCY493 fourth. None when the name has no
    such code (or a level outside 1–4, e.g. a postgraduate BU6007). A name
    holding two codes ('ITNE241 / ITCE416') counts by the first."""
    m = _LEVEL.search(name or '')
    if not m:
        return None
    level = int(m.group(1))
    return level if level in YEARS else None


def student_years(user_ids):
    """{user id: their university year}, judged from the courses they bought —
    the level they own most chapters at, the higher one on a tie. A student
    who bought nothing is judged by the courses they opened instead. Missing
    from the result when neither says anything."""
    def tally(qs):
        out = defaultdict(Counter)
        for uid, name, n in (qs.values('user_id', 'note__course__name').annotate(n=Count('id'))
                             .values_list('user_id', 'note__course__name', 'n')):
            level = course_level(name)
            if level:
                out[uid][level] += n
        return out

    bought = tally(_paid_access().filter(user_id__in=user_ids))
    looked = tally(DownloadLog.objects.filter(user_id__in=user_ids, note__isnull=False))
    years = {}
    for uid in user_ids:
        counts = bought.get(uid) or looked.get(uid)
        if counts:
            years[uid] = max(counts, key=lambda lvl, c=counts: (c[lvl], lvl))
    return years


def _row(user, segment=CampaignRecipient.MAIN, course='', detail=''):
    return {'user': user, 'segment': segment, 'course': course or '', 'detail': detail or ''}


# ── The audiences ─────────────────────────────────────────────────────────────
# Each returns the students the campaign would reach right now, as a list of
# {'user', 'segment', 'course', 'detail'}, the warmest first.

def winback_audience():
    """Signed up, never bought."""
    students = list(_exclude_buyers(_students()).order_by('name'))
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
        out.append(_row(u, segment, looked.get(u.pk, '')))
    out.sort(key=lambda r: rank[r['segment']])
    return out


def lapsed_audience():
    """Bought in an earlier semester, nothing in the current one. The detail is
    the semester they last bought in."""
    cur = Semester.current()
    if cur is None:
        return []
    now_ids = (set(_paid_access().filter(semester=cur).values_list('user_id', flat=True))
               | set(Order.objects.filter(status='paid', semester=cur)
                     .values_list('user_id', flat=True)))
    last = {}   # user id → (position, label) of the latest earlier semester they bought in
    for qs in (_paid_access(), Order.objects.filter(status='paid')):
        for uid, pos, label in (qs.filter(semester__position__lt=cur.position)
                                .values_list('user_id', 'semester__position', 'semester__label')
                                .distinct()):
            if uid not in last or pos > last[uid][0]:
                last[uid] = (pos, label)
    ids = set(last) - now_ids
    students = list(_students().filter(pk__in=ids).order_by('name'))
    courses = _courses_bought([u.pk for u in students])
    return [_row(u, course=courses.get(u.pk, ''), detail=last[u.pk][1]) for u in students]


def finish_audience():
    """Own some of a course's paid chapters, not all of them. The course named
    is the unfinished one they own the most of; the detail reads '3 of 7'."""
    totals = dict(Note.objects.filter(price__gt=0).values('course_id')
                  .annotate(n=Count('id')).values_list('course_id', 'n'))
    best = {}
    for uid, cid, name, n in (_paid_access()
                              .values('user_id', 'note__course_id', 'note__course__name')
                              .annotate(n=Count('id'))
                              .values_list('user_id', 'note__course_id', 'note__course__name', 'n')):
        total = totals.get(cid, 0)
        if n >= total:
            continue
        key = (n, -(total - n))
        if uid not in best or key > best[uid][0]:
            best[uid] = (key, name, n, total)
    students = list(_students().filter(pk__in=best).order_by('name'))
    students.sort(key=lambda u: -best[u.pk][2])
    return [_row(u, course=best[u.pk][1], detail=f'{best[u.pk][2]} of {best[u.pk][3]}')
            for u in students]


def loyal_audience():
    """Three or more paid orders — the ones who keep coming back."""
    counts = dict(Order.objects.filter(status='paid').values('user_id')
                  .annotate(n=Count('id')).filter(n__gte=LOYAL_MIN_ORDERS)
                  .values_list('user_id', 'n'))
    students = list(_students().filter(pk__in=counts))
    courses = _courses_bought([u.pk for u in students])
    students.sort(key=lambda u: (-counts[u.pk], u.name))
    return [_row(u, course=courses.get(u.pk, ''), detail=f'{counts[u.pk]} orders')
            for u in students]


def reviewer_audience():
    """Wrote a review. The course is the one their latest review is about."""
    course = {}
    for uid, name in Testimonial.objects.order_by('-created_at').values_list('user_id', 'course'):
        course.setdefault(uid, name)
    students = list(_students().filter(pk__in=course).order_by('name'))
    return [_row(u, course=course[u.pk]) for u in students]


def semester_audience():
    """Every student."""
    students = list(_students().order_by('name'))
    ids = [u.pk for u in students]
    bought = _courses_bought(ids)
    looked = _courses_looked_at(ids)
    return [_row(u, course=bought.get(u.pk) or looked.get(u.pk, '')) for u in students]


# ── Finals: complete the set ──────────────────────────────────────────────────
# Final exams, First Semester 2026/2027, from the University of Bahrain
# schedule. Each entry is the course codes sharing one exam and its date. A
# Notati course is matched by any code in its name, so 'ITNE110 / ITCE101'
# picks up the ITNE110 / ITCE101 exam. Replace this list each semester.
FINALS_PERCENT = 20
FINALS_LEAD_DAYS = 3          # the email goes this many days before the exam
EXAMS = [
    (('ACA112',), '2026-12-24'), (('ITNE240',), '2026-12-24'), (('ECON140',), '2026-12-24'),
    (('MGT230',), '2026-12-24'), (('ITCY201',), '2026-12-24'), (('LAW401',), '2026-12-24'),
    (('ITIS362',), '2026-12-24'), (('LAW303',), '2026-12-24'),
    (('ACC231',), '2026-12-26'), (('ITCY460',), '2026-12-26'), (('ACC112',), '2026-12-26'),
    (('ITIS204',), '2026-12-26'), (('MKT362',), '2026-12-26'),
    (('ITNE231', 'ITCE314'), '2026-12-27'), (('ITIS322', 'ITIS321'), '2026-12-27'),
    (('ITCY480',), '2026-12-27'), (('ITSE201',), '2026-12-27'),
    (('ITCY351',), '2026-12-28'), (('ITCY493',), '2026-12-28'), (('ITNE341',), '2026-12-28'),
    (('MKT268',), '2026-12-28'), (('ITNE481',), '2026-12-28'), (('ITIS252',), '2026-12-28'),
    (('MGT233',), '2026-12-29'), (('MKT462',), '2026-12-29'), (('ITIS103',), '2026-12-29'),
    (('ITNE233',), '2026-12-29'), (('ITCY470', 'ITIS466'), '2026-12-29'),
    (('ITCE248', 'ITCE352'), '2026-12-30'), (('ITNE352',), '2026-12-30'),
    (('LAW227',), '2026-12-30'), (('FIN221',), '2026-12-30'), (('LAW106',), '2026-12-30'),
    (('LAW327',), '2026-12-30'), (('ITIS266', 'ITIS265'), '2026-12-30'),
    (('ACC113',), '2026-12-31'), (('ITIS213',), '2026-12-31'), (('ITCC240',), '2026-12-31'),
    (('ITNE110', 'ITCE101'), '2026-12-31'), (('MKT261',), '2026-12-31'),
    (('ITCY441', 'ITNE350'), '2027-01-02'), (('ITCS342',), '2027-01-02'),
    (('ITNE241', 'ITCE416'), '2027-01-02'), (('MKT465',), '2027-01-02'),
]

_CODE = re.compile(r'([A-Za-z]{2,})\s*(\d{3})(?!\d)')


def course_codes(name):
    """{'ITNE110', 'ITCE101'} from 'ITNE110 / ITCE101'; spaces and case ignored."""
    return {(a + b).upper() for a, b in _CODE.findall(name or '')}


def exam_dates(course_name):
    """(first, last) exam date of a Notati course, or None if it has no exam.
    A course listing two codes with different exams (ACC112 / ACA112) gets
    both: the email goes before the first, the code lasts until the last, so
    nobody's code runs out before their own exam."""
    codes = course_codes(course_name)
    dates = sorted(date.fromisoformat(d) for exam_codes, d in EXAMS if codes & set(exam_codes))
    return (dates[0], dates[-1]) if dates else None


def finals_valid_until(course):
    """The end of the course's (last) exam day, Bahrain time."""
    _, last = exam_dates(course.name)
    return timezone.make_aware(datetime.combine(last, time(23, 59, 59)))


def finals_audience(course_id):
    """Students who own some of this course's paid chapters but not all of
    them. The detail reads '2 of 7'."""
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        return []
    total = Note.objects.filter(course=course, price__gt=0).count()
    owned = dict(_paid_access().filter(note__course=course).values('user_id')
                 .annotate(n=Count('id')).values_list('user_id', 'n'))
    students = list(_students().filter(pk__in=[u for u, n in owned.items() if n < total])
                    .order_by('name'))
    return [_row(u, course=course.name, detail=f'{owned[u.pk]} of {total}') for u in students]


def finals_schedule(today=None):
    """Every course with paid chapters and a final exam, earliest exam first:
    when its email is due, how many own part of it, and its campaign if sent."""
    today = today or timezone.localdate()
    totals = dict(Note.objects.filter(price__gt=0).values('course_id')
                  .annotate(n=Count('id')).values_list('course_id', 'n'))
    partial = Counter()
    eligible = set(_students().values_list('pk', flat=True))
    for uid, cid, n in (_paid_access().values('user_id', 'note__course_id')
                        .annotate(n=Count('id'))
                        .values_list('user_id', 'note__course_id', 'n')):
        if uid in eligible and n < totals.get(cid, 0):
            partial[cid] += 1
    sent = {}
    for c in Campaign.objects.filter(kind=Campaign.FINALS).order_by('created_at'):
        sent[c.course_id] = c
    rows = []
    for course in Course.objects.filter(pk__in=totals):
        dates = exam_dates(course.name)
        if not dates:
            continue
        first, last = dates
        send_on = first - timedelta(days=FINALS_LEAD_DAYS)
        campaign = sent.get(course.pk)
        if last < today:
            state = 'over'
        elif campaign:
            state = 'sent'
        elif today >= send_on:
            state = 'due'
        else:
            state = 'upcoming'
        rows.append({'course': course, 'first_exam': first, 'last_exam': last,
                     'send_on': send_on, 'partial': partial.get(course.pk, 0),
                     'state': state, 'campaign': campaign})
    rows.sort(key=lambda r: (r['first_exam'], r['course'].name))
    return rows


# ── The ready-made campaigns ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Template:
    kind: str
    title: str
    who: str               # one line: who it reaches
    percent: int           # starting offer, changeable before sending
    days: int
    prefix: str            # start of every code, so a code says where it came from
    audience: Callable
    listed: bool = True    # shown in the library; finals live in their own panel


TEMPLATES = {t.kind: t for t in [
    Template(Campaign.WINBACK, 'Never bought',
             'Signed up but never bought anything.', 20, 10, 'HELLO', winback_audience),
    Template(Campaign.LAPSED, 'Lapsed buyers',
             'Bought in an earlier semester, nothing this semester.', 15, 10, 'BACK',
             lapsed_audience),
    Template(Campaign.FINISH, 'Finish your course',
             'Own some chapters of a course but not all of them.', 15, 7, 'FINISH',
             finish_audience),
    Template(Campaign.LOYAL, 'Loyal customers',
             f'{LOYAL_MIN_ORDERS} or more paid orders. A thank-you to keep them coming back.',
             15, 14, 'THANKS', loyal_audience),
    Template(Campaign.REVIEWER, 'Reviewers reward',
             'Wrote a review. A thank-you for helping other students decide.',
             10, 30, 'REVIEW', reviewer_audience),
    Template(Campaign.SEMESTER, 'Semester start',
             'Every student. One offer to start the semester.', 10, 7, 'TERM',
             semester_audience),
    Template(Campaign.FINALS, 'Finals: complete the set',
             'Own some chapters of a course with a final exam coming, not all of them.',
             FINALS_PERCENT, FINALS_LEAD_DAYS, 'FINAL', finals_audience, listed=False),
]}

WINBACK_PERCENT = TEMPLATES[Campaign.WINBACK].percent
WINBACK_DAYS = TEMPLATES[Campaign.WINBACK].days


def clean_options(kind, data):
    """The admin's choices for one send, checked: percent 1–90, days 1–60,
    years from 1–4 or 'unknown', colleges as given ('' for students with no
    college). Raises ValueError with a sentence to show."""
    t = TEMPLATES[kind]

    def number(name, default, low, high):
        raw = data.get(name)
        if raw in (None, ''):
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'The {name} must be a whole number.') from exc
        if not low <= value <= high:
            raise ValueError(f'The {name} must be between {low} and {high}.')
        return value

    def as_list(name):
        raw = data.get(name)
        if raw is None:
            return []
        if isinstance(raw, str):
            raw = raw.split('|') if raw else []
        return [str(x).strip() for x in raw]

    years = []
    for y in as_list('years'):
        if y == 'unknown':
            years.append(y)
        elif y.isdigit() and int(y) in YEARS:
            years.append(int(y))
        elif y:
            raise ValueError('Years are 1 to 4, or "unknown".')
    course = None
    if kind == Campaign.FINALS:
        try:
            course = Course.objects.get(pk=int(data.get('course')))
        except (TypeError, ValueError, Course.DoesNotExist) as exc:
            raise ValueError('Pick the course this finals offer is for.') from exc
        if not exam_dates(course.name):
            raise ValueError(f'{course.name} has no final exam on the schedule.')
    return {
        'course': course,
        'percent': number('percent', t.percent, 1, 90),
        'days': number('days', t.days, 1, 60),
        'years': years,
        'colleges': as_list('colleges'),
        'skip_previous': data.get('skip_previous') in (True, 'true', '1', 1, 'on'),
    }


def audience(kind, opts=None):
    """The campaign's students right now, narrowed by the options, each with
    their year (or None). Returns (rows, facts) — facts being counts about the
    whole group before narrowing, for the page to show."""
    opts = opts or {}
    before = CampaignRecipient.objects.filter(campaign__kind=kind)
    if kind == Campaign.FINALS:
        course = opts.get('course')
        rows = finals_audience(course.pk) if course else []
        before = before.filter(campaign__course=course)
    else:
        rows = TEMPLATES[kind].audience()
    years = student_years([r['user'].pk for r in rows])
    previous = set(before.values_list('user_id', flat=True))
    for r in rows:
        r['year'] = years.get(r['user'].pk)
    facts = {
        'all': len(rows),
        'years': dict(Counter(str(r['year'] or 'unknown') for r in rows)),
        'colleges': dict(Counter(r['user'].college or '' for r in rows)),
        'had_it_before': sum(r['user'].pk in previous for r in rows),
    }
    if opts.get('years'):
        wanted = set(opts['years'])
        rows = [r for r in rows if (r['year'] or 'unknown') in wanted]
    if opts.get('colleges'):
        wanted = set(opts['colleges'])
        rows = [r for r in rows if (r['user'].college or '') in wanted]
    if opts.get('skip_previous'):
        rows = [r for r in rows if r['user'].pk not in previous]
    return rows, facts


def count(kind):
    """How many a campaign would reach now, before any narrowing."""
    return len(TEMPLATES[kind].audience())


def opted_out_count():
    return User.objects.filter(is_active=True, marketing_opt_out=True).exclude(role='admin').count()


# ── Making it ─────────────────────────────────────────────────────────────────

def _new_codes(n, prefix='HELLO'):
    """n fresh codes, none already in use — checked in one query, not n."""
    codes = set()
    while len(codes) < n:
        batch = {f'{prefix}-' + ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(5))
                 for _ in range(n - len(codes))}
        taken = set(DiscountCode.objects.filter(code__in=batch).values_list('code', flat=True))
        codes |= batch - taken
    return list(codes)[:n]


def valid_until(days, now=None):
    """The end of the last day, Bahrain time — 'valid until 28 December' then
    means the whole of the 28th."""
    local = timezone.localtime(now or timezone.now())
    return (local + timedelta(days=days)).replace(hour=23, minute=59, second=59, microsecond=0)


def winback_valid_until(now=None):
    return valid_until(WINBACK_DAYS, now)


def until_text(dt):
    local = timezone.localtime(dt)
    return f'{local.day} {local:%B}'


@transaction.atomic
def create(kind, admin, opts=None):
    """Make the campaign and a code for every student it reaches now.
    Returns the campaign, or None if there is nobody to reach.

    Everything is written in bulk — a handful of queries whatever the size of
    the audience. Made one row at a time it took over two hundred round trips
    to the database, longer than the server lets a request run, and the first
    real send was cut off and rolled back."""
    t = TEMPLATES[kind]
    opts = {'percent': t.percent, 'days': t.days, 'years': [], 'colleges': [],
            'skip_previous': False, 'course': None, **(opts or {})}
    rows, _ = audience(kind, opts)
    if not rows:
        return None
    course = opts.get('course')
    until = finals_valid_until(course) if kind == Campaign.FINALS else valid_until(opts['days'])
    campaign = Campaign.objects.create(
        kind=kind, percent=opts['percent'], valid_until=until, created_by=admin, course=course,
        filters={k: opts[k] for k in ('years', 'colleges', 'skip_previous') if opts.get(k)})
    codes = DiscountCode.objects.bulk_create([
        DiscountCode(code=code, kind=DiscountCode.PERCENT, percent=opts['percent'],
                     allowed_emails=[row['user'].email.strip().lower()], max_uses=1,
                     valid_until=until, active=True)
        for code, row in zip(_new_codes(len(rows), t.prefix), rows)
    ])
    CampaignRecipient.objects.bulk_create([
        CampaignRecipient(campaign=campaign, user=row['user'], segment=row['segment'],
                          course=row['course'][:200], detail=row['detail'][:120], code=code)
        for row, code in zip(rows, codes)
    ])
    return campaign


def create_winback(admin, **opts):
    return create(Campaign.WINBACK, admin, opts)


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


def render_email(kind, name, segment, course, detail, code, percent, until, shop_url,
                 unsubscribe_url):
    """{'subject', 'html'} of one campaign email."""
    from . import emails
    return {
        'subject': emails.offer_subject(kind, segment, course, detail, percent),
        'html': emails.build_offer_html(kind, name, segment, course, detail, code, percent,
                                        until, shop_url, unsubscribe_url),
    }


def email_for(recipient):
    """The subject and HTML one recipient gets."""
    c = recipient.campaign
    unsubscribe = f'{_api_root()}/unsubscribe/?t={unsubscribe_token(recipient.user)}'
    code = recipient.code.code if recipient.code else ''
    mail = render_email(c.kind, recipient.user.name, recipient.segment, recipient.course,
                        recipient.detail, code, c.percent, until_text(c.valid_until),
                        f'{_site_root()}/?code={code}', unsubscribe)
    return {'to': recipient.user.email, **mail, 'unsubscribe_url': unsubscribe}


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
