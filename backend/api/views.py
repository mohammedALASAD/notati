import math
from collections import Counter
import re
import time
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from rest_framework import generics, status, filters
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import (AuthenticationFailed, PermissionDenied,
                                      ValidationError as DRFValidationError)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.tokens import RefreshToken
from django.http import HttpResponse, JsonResponse
from django.utils.http import content_disposition_header
from django.shortcuts import get_object_or_404
from django.db.models import Q, Exists, OuterRef
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.conf import settings


def health(request):
    return JsonResponse({'status': 'ok'})
from .models import (
    User, Course, Note, NoteFile, Access, Upload, UploadFile,
    Testimonial, BagItem, Order, OrderItem, DiscountCode, DiscountRedemption,
    DownloadLog, Semester, Campaign, CampaignRecipient,
)
from .serializers import (
    RegisterSerializer, UserSerializer, UserAdminSerializer,
    CourseSerializer, NoteSerializer, NoteAdminSerializer,
    NoteFileSerializer, UploadFileSerializer,
    AccessSerializer, UploadSerializer, UploadAdminSerializer,
    TestimonialSerializer, TestimonialAdminSerializer,
    BagItemSerializer, OrderSerializer, DiscountCodeSerializer,
    SemesterSerializer,
)
from .permissions import IsAdmin, IsAdminOrReadOnly
from . import pdfutils, verification, emails, tracing, downloads
from .models import _course_key as models_course_key
from datetime import timedelta


def _cleanup_expired_uploads():
    """Delete uploads whose auto-delete timer has passed. Runs lazily on admin list load."""
    now = timezone.now()
    cutoff = now - timedelta(days=Upload.DEFAULT_RETENTION_DAYS)
    expired = list(
        Upload.objects.filter(delete_after__lte=now) |
        Upload.objects.filter(delete_after__isnull=True, created_at__lte=cutoff)
    )
    for upload in expired:
        upload.delete()  # post_delete signal cleans up Cloudinary files


# ── Student submissions ───────────────────────────────────────────────────────
# A submission is the file, not the form around it. Creating the Upload row
# first and attaching the files afterwards meant that when the second step
# failed — a file over Cloudinary's limit, a dropped connection, a worker
# recycled mid-request — the row survived with nothing in it. The admin saw a
# submission in the inbox, opened it, and found no file; the student saw an
# error and submitted again, leaving another empty row behind. So the whole
# submission is now made in one request, inside one transaction.

def _upload_file_error(f):
    """Why this file can't be accepted, or None if it can.

    Checked here as well as in the browser: the browser copy is there to fail
    fast, this one is there because a stale page or a direct POST can skip it."""
    max_mb = getattr(settings, 'MAX_UPLOAD_MB', 10)
    allowed = getattr(settings, 'ALLOWED_UPLOAD_EXTENSIONS', ['pdf', 'pptx', 'docx'])
    name = getattr(f, 'name', '') or 'file'
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in allowed:
        pretty = ', '.join('.' + e for e in allowed)
        return f'"{name}" is not a kind of file we can use. We accept {pretty}.'
    size = getattr(f, 'size', 0) or 0
    if size > max_mb * 1024 * 1024:
        return (f'"{name}" is {size / (1024 * 1024):.1f} MB. '
                f'The largest file we can take is {max_mb} MB — '
                f'please compress it or split it into parts.')
    if size == 0:
        return f'"{name}" is empty.'
    return None


# A submission that arrived with no file is kept, not swept: it is the only
# trace that a student tried and we lost it, and deleting it would also delete
# the course and chapter they typed. The admin list marks it instead, and the
# admin decides whether to chase the student or bin it.


# Pending orders older than this are auto-cancelled so the admin's Pending list
# stays focused on orders that still need action.
PENDING_ORDER_STALE_DAYS = 3


def _cancel_stale_pending_orders():
    """Move long-abandoned pending orders to 'cancelled'. Runs lazily on admin list load.
    Keeps the record (nothing is deleted) but frees any discount code they reserved."""
    cutoff = timezone.now() - timedelta(days=PENDING_ORDER_STALE_DAYS)
    stale = Order.objects.filter(status='pending', created_at__lte=cutoff)
    for order in stale:
        DiscountRedemption.objects.filter(order=order).delete()
    stale.update(status='cancelled')


# ── Cloudinary proxy helper ───────────────────────────────────────────────────

def _fetch_file_bytes(file_field):
    """Fetch raw bytes for a file field (via Cloudinary Admin API, which bypasses
    CDN delivery blocks, or from local storage). Returns (content, content_type)."""
    url = file_field.url

    if 'res.cloudinary.com' in url:
        import cloudinary
        import cloudinary.utils
        from django.conf import settings as _s
        cs = getattr(_s, 'CLOUDINARY_STORAGE', {})
        if cs:
            cloudinary.config(
                cloud_name=cs.get('CLOUD_NAME', ''),
                api_key=cs.get('API_KEY', ''),
                api_secret=cs.get('API_SECRET', ''),
                secure=True,
            )
        match = re.search(r'/raw/upload/(?:v\d+/)?(.+)$', url)
        if not match:
            raise ValueError('Cannot parse Cloudinary URL: ' + url)
        # For raw resources the full path including extension IS the public_id
        public_id = match.group(1)   # e.g. media/uploads/file.pdf
        private_url = cloudinary.utils.private_download_url(
            public_id, '',
            resource_type='raw',
            type='upload',
            attachment=True,
            expires_at=int(time.time()) + 300,
        )
        req = urllib.request.Request(private_url, headers={'User-Agent': 'Notati/1.0'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read(), resp.headers.get('Content-Type', 'application/octet-stream')

    return file_field.read(), 'application/octet-stream'


def _proxy_file_response(file_field):
    """Return a file as a download response."""
    content, content_type = _fetch_file_bytes(file_field)
    filename = file_field.name.split('/')[-1]
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    ip = xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR', '')
    return (ip or '')[:45]


def _alert_admin_of_activity(kind, user, obj):
    """Email the admin when a student places an order, uploads content, or leaves a
    review. Best-effort — a failure here must never break the student's action, and
    the admin's own actions are skipped to avoid self-notifications."""
    if getattr(user, 'role', None) == 'admin':
        return
    try:
        from .emails import send_admin_alert
        who = f'{user.name or "A student"} ({user.email})'
        if kind == 'order':
            items = list(obj.items.all())
            lines = '\n'.join(
                f'- {i.course_name} Ch.{i.chapter_number}: {i.chapter_title} (BD {i.price})'
                for i in items)
            # Says the money, not the rate: a flat-amount code has no rate.
            disc = (f'\nDiscount: {obj.discount_code} (-BD {obj.discount_amount:.3f})'
                    if obj.discount_code else '')
            subject = f'New order · {user.name or user.email}'
            message = (f'{who} placed an order.\n\n'
                       f'Order code: {obj.code or "-"}\n'
                       f'Items ({len(items)}):\n{lines}\n\n'
                       f'Subtotal: BD {obj.subtotal}{disc}\n'
                       f'Total: BD {obj.total}\n\n'
                       'Open the admin Orders page to confirm payment and grant access.')
        elif kind == 'upload':
            loc = ' · '.join(x for x in [obj.college, obj.course_name] if x)
            subject = f'New upload · {user.name or user.email}'
            message = (f'{who} uploaded content for review.\n\n'
                       f'Title: {obj.title}\n'
                       + (f'Course: {loc}\n' if loc else '')
                       + '\nReview it in the admin Content inbox.')
        else:  # review
            subject = f'New review · {user.name or user.email}'
            message = (f'{who} submitted a review'
                       + (f' for {obj.course}' if obj.course else '') + '.\n\n'
                       f'"{obj.text}"\n\n'
                       'Approve or remove it in the admin Testimonials page.')
        send_admin_alert(subject, message)
    except Exception:
        pass  # alerts are best-effort; never block the student's action


# Fingerprinting parses and rewrites the whole PDF in memory; for a very large
# file that can exhaust a small instance and get the worker killed mid-download.
# Above this size we serve the clean master (still logged) instead of risking it.
FINGERPRINT_MAX_BYTES = 10 * 1024 * 1024   # 10 MB


def _note_file_response(file_field, request, note, user=None, label=''):
    """Deliver a note's file. For an authenticated student we stamp the PDF with a
    per-(student, note) fingerprint and log the download, so a leaked copy can be
    traced back. Stamping is best-effort and never blocks the download.

    `user` is who is receiving the file. Normally that is the signed-in user;
    a direct download link (see downloads.py) names the student in its token
    instead, because a plain link the browser navigates to carries no login
    header. Either way the same student is stamped and logged."""
    content, content_type = _fetch_file_bytes(file_field)
    filename = downloads.filename_for(note, label, file_field.name.split('/')[-1])

    if user is None and request.user.is_authenticated:
        user = request.user
    # Admins are never counted or stamped: an admin checking their own chapter
    # is not a student reading it, and counting it would pollute the Insights
    # numbers with the admin's own testing. Sign in as a student to see an open
    # appear.
    if user and user.role != 'admin':
        code = tracing.code_for(user.id, note.id)
        # Fingerprint only what can be fingerprinted: a PDF under the size cap.
        # An oversized PDF would be parsed whole in memory and can OOM a small
        # instance; a non-PDF can't be stamped at all. Either way the open is
        # still counted — logging is separate from stamping.
        if pdfutils.is_pdf(content):
            if len(content) <= FINGERPRINT_MAX_BYTES:
                content = pdfutils.fingerprint_pdf(content, code)
            content_type = 'application/pdf'
        try:
            DownloadLog.objects.create(user=user, note=note, code=code,
                                       ip=_client_ip(request), semester=Semester.current())
        except Exception:
            pass  # never fail a download because logging hiccuped
    elif user is None and note.is_free:
        # Guest reading a free chapter (no account). We can't fingerprint without an
        # identity, but we still count the open — logged with no user, by IP.
        try:
            DownloadLog.objects.create(user=None, note=note, code='',
                                       ip=_client_ip(request), semester=Semester.current())
        except Exception:
            pass

    response = HttpResponse(content, content_type=content_type)
    # ?inline=1 asks to read it rather than save it: the browser shows the PDF
    # in a tab. That is how Preview works on a phone — a real link the browser
    # opens itself, where a JavaScript blob in a new tab is unreliable on iOS
    # and impossible inside the Instagram and WhatsApp browsers.
    inline = request.query_params.get('inline') in ('1', 'true') if hasattr(request, 'query_params') \
        else request.GET.get('inline') in ('1', 'true')
    response['Content-Disposition'] = content_disposition_header(not inline, filename)
    return response


def _download_user(request, kind, pk):
    """Who is asking for a file: the signed-in user, else whoever a direct
    download link's token names. Returns (user, bad_link) — bad_link is True
    when a token was presented but is expired, forged or for another file, so
    the caller can answer with a page a person can read rather than JSON,
    since a link is something the browser navigated to."""
    if request.user.is_authenticated:
        return request.user, False
    token = request.query_params.get('t')
    user = downloads.user_from_token(token, kind, pk)
    return user, bool(token) and user is None


def _expired_link():
    return HttpResponse(downloads.EXPIRED_PAGE, content_type='text/html', status=403)


def _sample_response(file_field, request, note):
    """Return a teaser preview (first pages crisp, rest blurred), inline.
    Non-PDF files are refused (we can't render/blur them)."""
    content, _ = _fetch_file_bytes(file_field)
    if not pdfutils.is_pdf(content):
        return Response({'detail': 'Preview not available for this file type.'},
                        status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE)
    sample = pdfutils.sample_pdf(content)
    # Count the look. Sampling is what a student does with a paid chapter they
    # don't own yet, so it is the interest signal Insights would otherwise miss.
    # Kept apart from opens by `kind`; the admin's own looks are never counted.
    user = request.user if request.user.is_authenticated else None
    if user is None or user.role != 'admin':
        try:
            DownloadLog.objects.create(user=user, note=note, kind='preview', code='',
                                       ip=_client_ip(request), semester=Semester.current())
        except Exception:
            pass  # never fail a preview because logging hiccuped
    response = HttpResponse(sample, content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="sample.pdf"'
    return response


# ── Auth ──────────────────────────────────────────────────────────────────────

def _tokens_for(user):
    refresh = RefreshToken.for_user(user)
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


# ── Login brute-force lockout ─────────────────────────────────────────────────
# After this many consecutive wrong passwords, the account is locked for the
# duration below. A successful login or a password reset clears the streak.
LOGIN_MAX_FAILED_ATTEMPTS = 4
LOGIN_LOCKOUT_DURATION = timedelta(hours=1)


def _register_failed_login(user):
    """Count one wrong-password attempt and lock the account once the limit is hit."""
    now = timezone.now()
    # A lock that has already expired resets the streak before we count again.
    if user.login_locked_until and user.login_locked_until <= now:
        user.failed_login_attempts = 0
        user.login_locked_until = None
    user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
    if user.failed_login_attempts >= LOGIN_MAX_FAILED_ATTEMPTS:
        user.login_locked_until = now + LOGIN_LOCKOUT_DURATION
    user.save(update_fields=['failed_login_attempts', 'login_locked_until'])


def _clear_login_lock(user):
    """Reset the failed-login streak after a successful auth or a password reset."""
    if user.failed_login_attempts or user.login_locked_until:
        user.failed_login_attempts = 0
        user.login_locked_until = None
        user.save(update_fields=['failed_login_attempts', 'login_locked_until'])


def _is_locked(user):
    return bool(user and user.login_locked_until and user.login_locked_until > timezone.now())


def _lockout_response(user):
    mins = max(1, math.ceil((user.login_locked_until - timezone.now()).total_seconds() / 60))
    return Response(
        {'detail': f'Too many failed attempts. This account is locked for about '
                   f'{mins} more minute{"s" if mins != 1 else ""}. '
                   f'Reset your password to sign in right away.'},
        status=status.HTTP_429_TOO_MANY_REQUESTS)


class ThrottledLoginView(TokenObtainPairView):
    """Login with two brute-force defences: per-IP rate limiting (throttle_scope)
    and per-account lockout after too many consecutive wrong passwords."""
    throttle_scope = 'login'

    def post(self, request, *args, **kwargs):
        # Opportunistic purge of never-activated signups on every login.
        verification.cleanup_unverified()

        email = (request.data.get('email') or '').strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()

        # Refuse a locked account before we even check the password.
        if _is_locked(user):
            return _lockout_response(user)

        try:
            response = super().post(request, *args, **kwargs)
        except AuthenticationFailed:
            # Wrong password (or unknown/inactive account). Only count it against a
            # real active account, so a non-existent email can never be "locked".
            if user:
                _register_failed_login(user)
                if _is_locked(user):
                    return _lockout_response(user)
            raise

        # Correct password — wipe any prior failed-attempt streak.
        if user:
            _clear_login_lock(user)
        return response


class RegisterView(APIView):
    """Create an INACTIVE account and email a 6-digit activation code.
    The account is unusable until verified, and is cleaned up if never activated."""
    permission_classes = [AllowAny]
    throttle_scope = 'register'

    def post(self, request):
        verification.cleanup_unverified()
        email = (request.data.get('email') or '').strip().lower()
        # Clear any prior unverified signup for this email so the user can retry.
        User.objects.filter(email__iexact=email, is_active=False).delete()
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        code = verification.issue_code(user, 'activate')
        emails.send_code_email(user, code, 'activate')
        return Response({'detail': 'Verification code sent.', 'email': user.email},
                        status=status.HTTP_201_CREATED)


class VerifyEmailView(APIView):
    """Activate an account with the emailed code, then log the user in."""
    permission_classes = [AllowAny]
    throttle_scope = 'verify'

    def post(self, request):
        email = (request.data.get('email') or '').strip().lower()
        code = (request.data.get('code') or '').strip()
        user = User.objects.filter(email__iexact=email, is_active=False).first()
        if not user:
            return Response(
                {'detail': 'No pending account for this email. It may have expired — please sign up again.'},
                status=status.HTTP_400_BAD_REQUEST)
        ok, msg = verification.check_code(user, 'activate', code)
        if not ok:
            return Response({'detail': msg}, status=status.HTTP_400_BAD_REQUEST)
        user.is_active = True
        user.save(update_fields=['is_active'])
        return Response(_tokens_for(user))


class ResendCodeView(APIView):
    """Re-issue an activation code for a pending account."""
    permission_classes = [AllowAny]
    throttle_scope = 'verify'

    def post(self, request):
        email = (request.data.get('email') or '').strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=False).first()
        if user:
            code = verification.issue_code(user, 'activate')
            emails.send_code_email(user, code, 'activate')
        return Response({'detail': 'If the account is pending, a new code was sent.'})


class PasswordForgotView(APIView):
    """Email a password-reset code to an existing active account."""
    permission_classes = [AllowAny]
    throttle_scope = 'verify'

    def post(self, request):
        email = (request.data.get('email') or '').strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            code = verification.issue_code(user, 'reset')
            emails.send_code_email(user, code, 'reset')
        # Don't reveal whether the email exists.
        return Response({'detail': 'If an account exists, a reset code was sent.'})


class PasswordResetView(APIView):
    """Verify a reset code and set a new password, then log the user in."""
    permission_classes = [AllowAny]
    throttle_scope = 'verify'

    def post(self, request):
        email = (request.data.get('email') or '').strip().lower()
        code = (request.data.get('code') or '').strip()
        new_password = request.data.get('new_password') or ''
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if not user:
            return Response({'detail': 'Invalid request.'}, status=status.HTTP_400_BAD_REQUEST)
        ok, msg = verification.check_code(user, 'reset', code)
        if not ok:
            return Response({'detail': msg}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(new_password, user)
        except DjangoValidationError as exc:
            return Response({'detail': ' '.join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(new_password)
        user.save(update_fields=['password'])
        # A successful reset also lifts any brute-force lock, so a student who was
        # locked out (even maliciously) can get back in immediately.
        _clear_login_lock(user)
        return Response(_tokens_for(user))


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


# ── Courses ───────────────────────────────────────────────────────────────────

class CourseListCreateView(generics.ListCreateAPIView):
    queryset = Course.objects.all()
    serializer_class = CourseSerializer
    permission_classes = [IsAdminOrReadOnly]
    filter_backends = [filters.SearchFilter]
    search_fields = ['name', 'college']


class CourseDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Course.objects.all()
    serializer_class = CourseSerializer
    permission_classes = [IsAdminOrReadOnly]


# ── Notes ─────────────────────────────────────────────────────────────────────

class NoteListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter]
    search_fields = ['chapter_title', 'description', 'course__name']

    def get_queryset(self):
        qs = Note.objects.select_related('course').prefetch_related('files').all()
        user = self.request.user
        if user.is_authenticated and user.role != 'admin':
            qs = qs.annotate(
                _user_has_access=Exists(
                    Access.objects.filter(note=OuterRef('pk'), user=user)
                )
            )
        course_id = self.request.query_params.get('course')
        if course_id:
            qs = qs.filter(course_id=course_id)
        return qs

    def get_serializer_class(self):
        if self.request.user.is_authenticated and self.request.user.role == 'admin':
            return NoteAdminSerializer
        return NoteSerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAdmin()]
        return [AllowAny()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class NoteDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Note.objects.select_related('course').prefetch_related('files').all()
    permission_classes = [IsAdminOrReadOnly]

    def get_serializer_class(self):
        if self.request.user.is_authenticated and self.request.user.role == 'admin':
            return NoteAdminSerializer
        return NoteSerializer


class NoteDownloadView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk):
        note = get_object_or_404(Note, pk=pk)
        user, bad_link = _download_user(request, 'note', pk)
        if bad_link:
            return _expired_link()
        if not note.is_free:
            if user is None:
                return Response({'detail': 'Login required.'}, status=status.HTTP_401_UNAUTHORIZED)
            if user.role != 'admin':
                has_access = note.access_grants.filter(user=user).exists()
                if not has_access:
                    return Response({'detail': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        if not note.pdf_file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _note_file_response(note.pdf_file, request, note, user=user)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _current_owners(note):
    """Students to tell about a chapter update: the ones who got it this
    semester. Someone who bought it a term ago has moved on — the chapter they
    paid for is the one they sat that term's exam with, and mailing them about
    a revision for this term's students is noise, not service."""
    semester = Semester.current()
    # Narrowed on the grants themselves, not by chaining two filters across the
    # relation: chaining joins twice, which would match a student holding *some*
    # grant on this chapter and *some* grant this term — even if those are two
    # different grants, from two different terms.
    grants = Access.objects.filter(note=note)
    if semester:
        grants = grants.filter(semester=semester)
    return User.objects.filter(pk__in=grants.values('user_id')).exclude(role='admin')


class NoteNotifyUpdateView(APIView):
    """Admin action: email this semester's owners of a chapter that we've
    published an updated version, nudging them to the new one. Best-effort per
    recipient — a mail failure for one student never aborts the rest.

    GET answers how many would be mailed, so the admin can see the number
    before deciding to send."""
    permission_classes = [IsAdmin]

    def get(self, request, pk):
        note = get_object_or_404(Note.objects.select_related('course'), pk=pk)
        semester = Semester.current()
        return Response({'count': _current_owners(note).count(),
                         'semester': semester.label if semester else None})

    def post(self, request, pk):
        note = get_object_or_404(Note.objects.select_related('course'), pk=pk)
        owners = _current_owners(note)
        count = 0
        for u in owners:
            try:
                emails.send_chapter_updated_email(u, note)
                count += 1
            except Exception:
                pass  # keep notifying the others
        semester = Semester.current()
        return Response({'detail': f'Notified {count} student{"" if count == 1 else "s"}.',
                         'count': count,
                         'semester': semester.label if semester else None})


class UploadDownloadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        upload = get_object_or_404(Upload, pk=pk)
        if request.user.role != 'admin' and upload.user != request.user:
            return Response({'detail': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        if not upload.file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _proxy_file_response(upload.file)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ── NoteFile ──────────────────────────────────────────────────────────────────

class NoteFileListCreateView(generics.ListCreateAPIView):
    serializer_class = NoteFileSerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAdmin()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        nf = serializer.save()
        _touch(nf.note)

    def get_queryset(self):
        user = self.request.user
        qs = NoteFile.objects.select_related('note__course').all()
        note_id = self.request.query_params.get('note')
        if note_id:
            qs = qs.filter(note_id=note_id)
        # Students only see files for free notes or notes they've been granted.
        if not (user.is_authenticated and user.role == 'admin'):
            qs = qs.filter(
                Q(note__price=0) | Q(note__access_grants__user=user)
            ).distinct()
        return qs


def _touch(note):
    """Mark a chapter as changed. Adding or removing a file changes what the
    student receives just as much as editing the title does, but it never goes
    through Note.save(), so the stamp has to be nudged by hand."""
    if note:
        Note.objects.filter(pk=note.pk).update(updated_at=timezone.now())


class NoteFileDetailView(generics.RetrieveDestroyAPIView):
    queryset = NoteFile.objects.all()
    serializer_class = NoteFileSerializer
    permission_classes = [IsAdmin]

    def perform_destroy(self, instance):
        note = instance.note
        super().perform_destroy(instance)
        _touch(note)


class NoteFileDownloadView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk):
        nf = get_object_or_404(NoteFile, pk=pk)
        note = nf.note
        user, bad_link = _download_user(request, 'file', pk)
        if bad_link:
            return _expired_link()
        if not note.is_free:
            if user is None:
                return Response({'detail': 'Login required.'}, status=status.HTTP_401_UNAUTHORIZED)
            if user.role != 'admin':
                if not note.access_grants.filter(user=user).exists():
                    return Response({'detail': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        if not nf.file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _note_file_response(nf.file, request, note, user=user, label=nf.label)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class NoteFileSampleView(APIView):
    """First couple of pages of a note file as a watermarked sample — open to all
    so prospective buyers can judge quality before purchasing."""
    permission_classes = [AllowAny]
    throttle_scope = 'sample'

    def get(self, request, pk):
        nf = get_object_or_404(NoteFile, pk=pk)
        if not nf.file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _sample_response(nf.file, request, nf.note)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class NoteSampleView(APIView):
    """Sample preview for a legacy single-file note (note.pdf_file)."""
    permission_classes = [AllowAny]
    throttle_scope = 'sample'

    def get(self, request, pk):
        note = get_object_or_404(Note, pk=pk)
        if not note.pdf_file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _sample_response(note.pdf_file, request, note)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ── UploadFile ────────────────────────────────────────────────────────────────

class UploadFileListCreateView(generics.ListCreateAPIView):
    serializer_class = UploadFileSerializer
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer):
        """Attach a file to a submission that is yours, if we can accept it.

        The form sends its files with the submission now, so this is the path
        for adding one to a submission that already exists. It used to take
        any upload id at all, which let one student bolt a file onto another
        student's submission."""
        upload = serializer.validated_data.get('upload')
        user = self.request.user
        if upload and user.role != 'admin' and upload.user_id != user.id:
            raise PermissionDenied('That submission is not yours.')
        problem = _upload_file_error(serializer.validated_data.get('file'))
        if problem:
            raise DRFValidationError({'detail': problem})
        serializer.save()

    def get_queryset(self):
        user = self.request.user
        qs = UploadFile.objects.select_related('upload').all()
        if user.role != 'admin':
            qs = qs.filter(upload__user=user)
        upload_id = self.request.query_params.get('upload')
        if upload_id:
            qs = qs.filter(upload_id=upload_id)
        return qs


class UploadFileDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = UploadFileSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'admin':
            return UploadFile.objects.all()
        return UploadFile.objects.filter(upload__user=user)


class UploadFileDownloadView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        uf = get_object_or_404(UploadFile, pk=pk)
        if request.user.role != 'admin' and uf.upload.user != request.user:
            return Response({'detail': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        if not uf.file:
            return Response({'detail': 'No file attached.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return _proxy_file_response(uf.file)
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ── Access ────────────────────────────────────────────────────────────────────

class AccessListCreateView(generics.ListCreateAPIView):
    serializer_class = AccessSerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAdmin()]
        return [IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'admin':
            qs = Access.objects.select_related('user', 'note__course', 'granted_by').all()
            student_id = self.request.query_params.get('user')
            if student_id:
                qs = qs.filter(user_id=student_id)
            note_id = self.request.query_params.get('note')
            if note_id:
                qs = qs.filter(note_id=note_id)
            return qs
        return Access.objects.filter(user=user).select_related('note__course')

    def perform_create(self, serializer):
        # Hand-granted access is filed under the running term, and its price is
        # frozen at today's list price — so it lands in the right column of the
        # sales record and stays worth what it was worth when it went out.
        serializer.save(granted_by=self.request.user, semester=Semester.current(),
                        price=serializer.validated_data['note'].price)


class AccessDetailView(generics.RetrieveDestroyAPIView):
    queryset = Access.objects.all()
    serializer_class = AccessSerializer
    permission_classes = [IsAdmin]


# ── Uploads ───────────────────────────────────────────────────────────────────

class UploadListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'admin':
            _cleanup_expired_uploads()
            return Upload.objects.select_related('user').prefetch_related('files').all()
        return Upload.objects.filter(user=user).prefetch_related('files')

    def get_serializer_class(self):
        if self.request.user.role == 'admin':
            return UploadAdminSerializer
        return UploadSerializer

    def create(self, request, *args, **kwargs):
        """Take the whole submission — details and files — in one request.

        The files arrive as repeated `files` parts, with their labels in the
        matching `file_labels` parts. Everything is written inside one
        transaction, so a file the storage refuses takes the submission row
        down with it instead of leaving an empty one in the admin's inbox."""
        files = request.FILES.getlist('files')
        labels = request.data.getlist('file_labels') if hasattr(request.data, 'getlist') else []

        # Reject the whole submission before writing anything, and name every
        # bad file at once — fixing them one round-trip at a time is miserable.
        problems = [msg for msg in (_upload_file_error(f) for f in files) if msg]
        if problems:
            return Response({'detail': ' '.join(problems)},
                            status=status.HTTP_400_BAD_REQUEST)

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        stored = []
        try:
            with transaction.atomic():
                upload = serializer.save()
                for i, f in enumerate(files):
                    uf = UploadFile.objects.create(
                        upload=upload, file=f,
                        label=(labels[i] if i < len(labels) else '') or '')
                    stored.append(uf.file)
        except Exception as exc:
            # The rows are gone with the transaction; the bytes may already be
            # at the storage provider, so take those back too rather than
            # leaving them to be paid for and never used.
            for f in stored:
                try:
                    f.storage.delete(f.name)
                except Exception:
                    pass
            return Response(
                {'detail': 'We could not store your file, so nothing was saved. '
                           'Please try again — if it keeps failing, email us and '
                           f'we will take it by hand. ({exc.__class__.__name__})'},
                status=status.HTTP_502_BAD_GATEWAY)

        # Only now is there something for the admin to look at.
        _alert_admin_of_activity('upload', request.user, upload)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)


class UploadDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'admin':
            return Upload.objects.all()
        return Upload.objects.filter(user=user)

    def get_serializer_class(self):
        if self.request.user.role == 'admin':
            return UploadAdminSerializer
        return UploadSerializer


# ── Admin: Users ──────────────────────────────────────────────────────────────

class AdminUserListView(generics.ListAPIView):
    serializer_class = UserAdminSerializer
    permission_classes = [IsAdmin]
    filter_backends = [filters.SearchFilter]
    search_fields = ['email', 'name', 'college']

    def get_queryset(self):
        # Purge expired never-activated signups, then only show real (active)
        # accounts — unverified placeholders shouldn't clutter the list or DB.
        verification.cleanup_unverified()
        return User.objects.filter(is_active=True).order_by('name')


class AdminUserDetailView(generics.RetrieveUpdateAPIView):
    queryset = User.objects.all()
    serializer_class = UserAdminSerializer
    permission_classes = [IsAdmin]


class AdminUserProfileView(APIView):
    """Everything known about one student, on one page.

    The money here has to agree with Insights and the sales record, so a
    chapter is valued exactly the way `admin_sales` values it: the net price
    from the paid order that bought it, failing that the price frozen on the
    grant, failing that today's list price (only for grants older than that
    field). Anything else and the same student would be worth one number here
    and a different one on the Sales page."""
    permission_classes = [IsAdmin]

    def get(self, request, pk):
        from django.db.models import Count, Max

        user = User.objects.filter(pk=pk, is_active=True).first()
        if not user:
            return Response({'detail': 'No such user.'},
                            status=status.HTTP_404_NOT_FOUND)

        orders = list(Order.objects.filter(user=user)
                      .prefetch_related('items').order_by('-created_at'))
        # What each chapter in a *paid* order actually cost, discount included.
        # Keyed by note: a student can only hold one grant per chapter, so a
        # repeat purchase of the same chapter can't happen.
        paid_unit = {}
        for order in orders:
            if order.status != 'paid':
                continue
            nets = order.line_nets()
            for it in order.items.all():
                if it.note_id:
                    paid_unit[it.note_id] = nets.get(it.pk, it.price or Decimal('0'))

        grants = (Access.objects.filter(user=user)
                  .select_related('note__course', 'semester')
                  .order_by('note__course__name', 'note__chapter_number'))

        chapters, spent, listed, free_held = [], Decimal('0'), Decimal('0'), 0
        for g in grants:
            note = g.note
            if note.is_free:
                # A grant on a chapter that is free today — it was paid for and
                # later made free, or granted before the price was dropped.
                # It cost nothing now, so it stays out of the spend.
                free_held += 1
                continue
            unit = paid_unit.get(note.id)
            # No paid order line for it means the admin unlocked it by hand.
            bought = unit is not None
            if unit is None:
                unit = g.price if g.price is not None else note.price
            spent += unit
            listed += note.price
            chapters.append({
                'id': note.id,
                'course_name': note.course.name,
                'college': note.course.college,
                'chapter_number': note.chapter_number,
                'chapter_title': note.chapter_title,
                'list_price': str(note.price),
                'paid': f'{unit:.3f}',
                'source': 'order' if bought else 'hand',
                'semester': g.semester.label if g.semester else '',
                'granted_at': g.granted_at,
            })

        paid_orders = [o for o in orders if o.status == 'paid']
        paid_dates = [o.paid_at or o.created_at for o in paid_orders]

        # Reading activity: how much of what they hold they actually open.
        log = DownloadLog.objects.filter(user=user, note__isnull=False)
        activity = log.aggregate(
            opens=Count('id', filter=Q(kind='open')),
            chapters_opened=Count('note_id', distinct=True, filter=Q(kind='open')),
            previews=Count('id', filter=Q(kind='preview')),
            last_seen=Max('created_at'),
        )

        review = user.testimonials.order_by('-created_at').first()
        uploads = Upload.objects.filter(user=user)

        return Response({
            'id': user.id,
            'name': user.name,
            'email': user.email,
            'phone': user.phone,
            'college': user.college,
            'role': user.role,
            'joined_at': user.created_at,
            'spend': {
                # What they actually handed over, after every discount.
                'total': f'{spent:.3f}',
                # What the same chapters list at today — the gap is what
                # discounts and price changes have given away.
                'list_total': f'{listed:.3f}',
                'saved': f'{listed - spent:.3f}',
                'paid_chapters': len(chapters),
                'free_chapters_held': free_held,
                'orders_paid': len(paid_orders),
                'orders_pending': sum(1 for o in orders if o.status == 'pending'),
                'orders_cancelled': sum(1 for o in orders if o.status == 'cancelled'),
                'first_purchase': min(paid_dates) if paid_dates else None,
                'last_purchase': max(paid_dates) if paid_dates else None,
            },
            'chapters': chapters,
            'orders': [{
                'id': o.id,
                'code': o.code,
                'status': o.status,
                'subtotal': str(o.subtotal),
                'discount_code': o.discount_code,
                'discount_amount': str(o.discount_amount or 0),
                'total': str(o.total),
                'item_count': len(o.items.all()),
                'created_at': o.created_at,
                'paid_at': o.paid_at,
            } for o in orders],
            'activity': {
                'opens': activity['opens'] or 0,
                'chapters_opened': activity['chapters_opened'] or 0,
                'previews': activity['previews'] or 0,
                'last_seen': activity['last_seen'],
                'uploads': uploads.count(),
                'uploads_approved': uploads.filter(status='approved').count(),
            },
            'review': {
                'id': review.id,
                'rating': review.rating,
                'text': review.text,
                'course': review.course,
                'approved': review.approved,
                'created_at': review.created_at,
            } if review else None,
        })


# ── Stats (admin dashboard) ───────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAdmin])
def admin_stats(request):
    return Response({
        'students': User.objects.filter(role='student').count(),
        'notes':    Note.objects.count(),
        'courses':  Course.objects.count(),
        'uploads':  Upload.objects.filter(status='pending').count(),
        'accesses': Access.objects.count(),
    })


def _semester_filter(request):
    """The ?semester= the admin picked, or None for every semester at once.
    Returns (semester_or_None, ok) — ok is False if the id doesn't exist, so the
    caller can answer with an empty result rather than silently showing all."""
    raw = (request.query_params.get('semester') or '').strip()
    if not raw or raw == 'all':
        return None, True
    # 'current' lets Insights ask for this term's numbers straight away,
    # instead of first fetching the semester list just to learn its id.
    if raw == 'current':
        semester = Semester.current()
        return semester, semester is not None
    semester = Semester.objects.filter(pk=raw).first() if raw.isdigit() else None
    return semester, semester is not None


@api_view(['GET'])
@permission_classes([IsAdmin])
def admin_sales(request):
    from collections import defaultdict

    # One semester at a time, or all of them. Filtering the access grants is
    # what scopes it — a grant is the unit this page counts as a sale.
    semester, ok = _semester_filter(request)
    if not ok:
        return Response({'total_revenue': '0.000', 'total_gross_revenue': '0.000',
                         'total_sales': 0, 'total_discounted_sales': 0, 'rows': [],
                         'history': None})

    # What each student actually paid per note, from PAID orders (net of any
    # order-level discount). Lets revenue reflect discounts instead of list price.
    paid_map = {}
    for order in (Order.objects.filter(status='paid')
                  .prefetch_related('items').only('id', 'user_id', 'discount_amount',
                                                  'discount_percent')):
        nets = order.line_nets()
        discounted = (order.discount_amount or 0) > 0 or (order.discount_percent or 0) > 0
        for it in order.items.all():
            if it.note_id:
                paid_map[(order.user_id, it.note_id)] = (
                    float(nets.get(it.pk, it.price or 0)), discounted)

    notes = (
        Note.objects.select_related('course')
        .filter(price__gt=0)
        .order_by('course__college', 'course__name', 'chapter_number')
    )
    note_ids = [n.id for n in notes]
    grants = Access.objects.filter(note_id__in=note_ids)
    if semester:
        grants = grants.filter(semester=semester)
    grants_by_note = defaultdict(list)
    for note_id, user_id, frozen in grants.values_list('note_id', 'user_id', 'price'):
        grants_by_note[note_id].append((user_id, frozen))

    rows = []
    total_revenue = 0.0       # after discounts
    total_gross = 0.0         # at list price
    total_sales = 0
    total_discounted = 0
    for n in notes:
        uids = grants_by_note.get(n.id, [])
        if not uids:
            continue
        list_price = float(n.price)
        sales = revenue = gross = discounted = 0
        for uid, frozen in uids:
            sales += 1
            # What this copy was worth when it went out: the order's net price
            # if there was one, else the price frozen on the grant, else (for
            # rows older than that field) today's list price.
            fallback = float(frozen) if frozen is not None else list_price
            unit, had = paid_map.get((uid, n.id), (fallback, False))
            revenue += unit
            gross += list_price
            if had:
                discounted += 1
        total_revenue += revenue
        total_gross += gross
        total_sales += sales
        total_discounted += discounted
        rows.append({
            'id': n.id,
            'college': n.course.college,
            'course_name': n.course.name,
            'chapter_number': n.chapter_number,
            'chapter_title': n.chapter_title,
            'price': str(n.price),
            'sales': sales,
            'discounted_sales': discounted,
            'revenue': f'{revenue:.3f}',           # net of discounts
            'gross_revenue': f'{gross:.3f}',
        })
    # The semesters before the website, from the hand-kept record, so picking
    # an old term shows what sold then and 'all semesters' really is all of
    # them. None for the website's own terms — the page reads as before.
    from .history import history_for_insights
    return Response({
        'total_revenue': f'{total_revenue:.3f}',          # net of discounts
        'total_gross_revenue': f'{total_gross:.3f}',
        'total_sales': total_sales,
        'total_discounted_sales': total_discounted,
        'rows': rows,
        'history': history_for_insights(semester),
    })


@api_view(['GET'])
@permission_classes([IsAdmin])
def admin_note_views(request):
    """Per-chapter readership from the download log.

    The headline number is people, not clicks: 'readers' counts each student
    once per chapter however many times they opened it, because a student who
    reads one chapter thirty times is one reader, and counting the clicks
    drowned out every other chapter. 'opens' keeps the raw total alongside it —
    the gap between the two is how heavily a chapter is re-read.

    Guests have no account to count, so they are counted by device address:
    close enough to be useful, and it undercounts a lecture hall sharing one
    campus connection. 'previews' is the same headcount for the blurred
    sample — a paid chapter a student hasn't bought can only be previewed, so
    without it a chapter that draws interest but few buyers looks untouched.

    Pass ?from=YYYY-MM-DD and/or ?to=YYYY-MM-DD to count only opens inside that
    date range — both ends inclusive and read as calendar days in the site's
    timezone, so 'to' covers the whole of that day. Either end can be left out
    for an open-ended range. ?days=N (last N days) is the older form; it is
    still honoured so a not-yet-redeployed frontend keeps filtering correctly.
    Note that 'purchases' is always the all-time owner count — a time window
    narrows the reading activity, not who owns the chapter."""
    from django.db.models import Count
    logs = DownloadLog.objects.filter(note__isnull=False)

    semester, ok = _semester_filter(request)
    if not ok:
        return Response([])
    if semester:
        logs = logs.filter(semester=semester)

    def _day(param):
        """A ?from=/?to= value as a date, or None if absent or unparseable."""
        raw = (request.query_params.get(param) or '').strip()
        if not raw:
            return None
        try:
            return parse_date(raw)
        except ValueError:      # well-formed but not a real date, e.g. 2026-02-31
            return None

    day_from, day_to = _day('from'), _day('to')
    if day_from and day_to and day_from > day_to:
        day_from, day_to = day_to, day_from     # tolerate a back-to-front range
    if day_from:
        logs = logs.filter(created_at__date__gte=day_from)
    if day_to:
        logs = logs.filter(created_at__date__lte=day_to)
    if not (day_from or day_to):
        try:
            days = int(request.query_params.get('days') or 0)
        except (TypeError, ValueError):
            days = 0
        if days > 0:
            logs = logs.filter(created_at__gte=timezone.now() - timedelta(days=days))
    opened = Q(kind='open')
    previewed = Q(kind='preview')
    guest = Q(user_id__isnull=True)
    rows = (
        logs.values('note_id')
        .annotate(
            opens=Count('id', filter=opened),
            students=Count('user_id', distinct=True, filter=opened),
            # Distinct *devices*, not opens: one guest refreshing ten times is
            # one guest. Count(distinct) ignores NULL user ids by itself, so
            # these two never double-count the same person.
            guests=Count('ip', distinct=True, filter=opened & guest),
            preview_students=Count('user_id', distinct=True, filter=previewed),
            preview_guests=Count('ip', distinct=True, filter=previewed & guest),
        )
        # Capped so a runaway log can't build a huge response. The real bound is
        # the catalogue — one row per chapter that has ever been opened — so this
        # sits well above it; the CSV export takes these rows, and truncating
        # early would quietly hand back an incomplete spreadsheet.
        .order_by('-opens')[:2000]
    )
    purchase_filter = Q(access_grants__semester=semester) if semester else Q()
    notes = {
        n.id: n for n in
        Note.objects.select_related('course')
        .annotate(purchase_count=Count('access_grants', filter=purchase_filter))
        .filter(id__in=[r['note_id'] for r in rows])
    }
    data = []
    for r in rows:
        n = notes.get(r['note_id'])
        if not n:
            continue
        data.append({
            'id': n.id,
            'chapter_number': n.chapter_number,
            'chapter_title': n.chapter_title,
            'course_name': n.course.name,
            'college': n.course.college,
            'is_free': n.is_free,
            'price': str(n.price),
            # A student and a guest are never the same row, so the two
            # headcounts simply add up to the chapter's readership.
            'readers': r['students'] + r['guests'],
            'opens': r['opens'],
            'students': r['students'],
            'guests': r['guests'],
            'previews': r['preview_students'] + r['preview_guests'],
            # How many students own this chapter. Free chapters are never bought,
            # so they report null and the UI leaves the cell blank.
            'purchases': None if n.is_free else n.purchase_count,
        })
    return Response(data)


# ── Sales workbook ────────────────────────────────────────────────────────────

class SalesWorkbookView(APIView):
    """Download the whole sales record as a spreadsheet.

    Built fresh from the database on every request, so it is always current and
    never needs merging. Numbers opens .xlsx natively on every Apple device."""
    permission_classes = [IsAdmin]

    def get(self, request):
        from . import workbook
        filename, blob = workbook.build_sales_workbook()
        response = HttpResponse(
            blob,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Content-Length'] = str(len(blob))
        return response


class SemesterListView(generics.ListCreateAPIView):
    """The semester list, and the one that new sales file under."""
    serializer_class = SemesterSerializer
    permission_classes = [IsAdmin]
    queryset = Semester.objects.all()

    def list(self, request, *args, **kwargs):
        from django.db.models import Count
        current = Semester.current()        # may advance itself past a start date
        # Every semester's sales in one grouped query, not one query each.
        counts = dict(Access.objects.filter(note__price__gt=0, semester__isnull=False)
                      .values('semester').annotate(n=Count('id'))
                      .values_list('semester', 'n'))
        ctx = {'sales_counts': counts}
        return Response({
            'current': SemesterSerializer(current, context=ctx).data if current else None,
            'semesters': SemesterSerializer(self.get_queryset(), many=True, context=ctx).data,
        })

    def perform_create(self, serializer):
        # A new semester lands after the last one unless a position is given.
        if not serializer.validated_data.get('position'):
            last = Semester.objects.order_by('-position').first()
            serializer.validated_data['position'] = (last.position + 1) if last else 1
        serializer.save()


class SemesterDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = SemesterSerializer
    permission_classes = [IsAdmin]
    queryset = Semester.objects.all()

    def patch(self, request, *args, **kwargs):
        semester = self.get_object()
        if request.data.get('is_current'):
            semester.make_current()
            return Response(SemesterSerializer(semester).data)
        return super().patch(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        semester = self.get_object()
        if semester.orders.exists() or semester.access_grants.exists():
            return Response(
                {'detail': 'This semester has sales recorded against it and cannot be deleted.'},
                status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)


# ── Leak tracing ──────────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAdmin])
def admin_trace(request):
    """Reverse a fingerprint code found in a leaked PDF back to the student(s)."""
    code = request.query_params.get('code', '')
    if not code.strip():
        return Response({'detail': 'Provide a ?code= to look up.'},
                        status=status.HTTP_400_BAD_REQUEST)
    return Response({'code': code.strip().upper(), 'matches': tracing.find_by_code(code)})


# ── Testimonials ──────────────────────────────────────────────────────────────

class TestimonialPublicView(generics.ListAPIView):
    """Approved reviews, for the landing page and for the course a student is
    deciding on. ?course=ITIS103 narrows to that course, folding renamed codes
    together the way the sales record does, so a review of 'ITIS103' shows on
    'ITIS103 / ITIS104'. Featured ones lead, then the newest."""
    serializer_class   = TestimonialSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        qs = (Testimonial.objects.select_related('user')
              .filter(approved=True).order_by('-featured', '-created_at'))
        course = (self.request.query_params.get('course') or '').strip()
        if course:
            key = models_course_key(course)
            ids = [t.id for t in qs if models_course_key(t.course) == key]
            qs = qs.filter(id__in=ids)
        return qs


class ReviewPromptView(APIView):
    """Should we ask this student for a review, and about what?

    Asked for after they have paid, because that is the moment they have the
    notes in hand and an opinion worth having. Saying 'not now' puts it away
    for that purchase; a later order asks again."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        order = (Order.objects.filter(user=user, status='paid', paid_at__isnull=False)
                 .order_by('-paid_at').first())
        if not order:
            return Response({'ask': False})
        if user.review_prompt_dismissed_at and user.review_prompt_dismissed_at >= order.paid_at:
            return Response({'ask': False})
        # Already said their piece since paying? Then nothing more to ask.
        if Testimonial.objects.filter(user=user, created_at__gte=order.paid_at).exists():
            return Response({'ask': False})
        # Suggest the course they bought most of, so the form opens filled in.
        counts = {}
        for it in order.items.all():
            if it.course_name:
                counts[it.course_name] = counts.get(it.course_name, 0) + 1
        course = max(counts, key=counts.get) if counts else ''
        return Response({
            'ask': True,
            'course': course,
            'chapters': order.items.count(),
            'paid_at': order.paid_at,
        })

    def post(self, request):
        """'Not now.' Remembered on the account, so it does not reappear on
        the next device or the next page load."""
        request.user.review_prompt_dismissed_at = timezone.now()
        request.user.save(update_fields=['review_prompt_dismissed_at'])
        return Response({'ask': False})


class TestimonialCreateView(generics.CreateAPIView):
    serializer_class   = TestimonialSerializer
    permission_classes = [IsAuthenticated]

    def perform_create(self, serializer):
        testimonial = serializer.save()
        _alert_admin_of_activity('review', self.request.user, testimonial)


class TestimonialAdminListView(generics.ListAPIView):
    serializer_class   = TestimonialAdminSerializer
    permission_classes = [IsAdmin]

    def get_queryset(self):
        return Testimonial.objects.select_related('user').all()


class TestimonialAdminDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class   = TestimonialAdminSerializer
    permission_classes = [IsAdmin]
    queryset           = Testimonial.objects.all()


# ── Bag ───────────────────────────────────────────────────────────────────────

class BagView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        items = BagItem.objects.filter(user=request.user).select_related('note__course')
        return Response(BagItemSerializer(items, many=True).data)

    def post(self, request):
        note_id = request.data.get('note_id')
        if not note_id:
            return Response({'detail': 'note_id required.'}, status=status.HTTP_400_BAD_REQUEST)
        note = get_object_or_404(Note, pk=note_id)
        item, _ = BagItem.objects.get_or_create(user=request.user, note=note)
        return Response(BagItemSerializer(item).data, status=status.HTTP_201_CREATED)

    def delete(self, request):
        note_id = request.data.get('note_id')
        if not note_id:
            return Response({'detail': 'note_id required.'}, status=status.HTTP_400_BAD_REQUEST)
        BagItem.objects.filter(user=request.user, note_id=note_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BagClearView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        BagItem.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# ── Orders ────────────────────────────────────────────────────────────────────

def _resolve_discount(code_str, user, subtotal=None):
    """Look up a discount code and check this student can use it on this basket
    right now. Returns (DiscountCode | None, error_message | None).

    `subtotal` is the basket before any discount — the figure a minimum spend is
    measured against. Passing None skips only that check."""
    code_str = (code_str or '').strip().upper()
    if not code_str:
        return None, 'Enter a code.'
    try:
        code = DiscountCode.objects.get(code=code_str)
    except DiscountCode.DoesNotExist:
        return None, 'This code is not valid.'
    reason = code.reason_invalid(timezone.now(), user=user, subtotal=subtotal)
    if reason:
        return None, reason
    if DiscountRedemption.objects.filter(code=code, user=user).exists():
        return None, 'You have already used this code.'
    return code, None


def _bag_subtotal(request, notes=None):
    """What the basket costs before any discount. Prefers the notes the client
    says it is buying, falling back to the server-side bag."""
    if notes is None:
        ids = request.data.get('note_ids') or []
        notes = (Note.objects.filter(pk__in=ids) if ids
                 else Note.objects.filter(bag_items__user=request.user))
    return sum((n.price or Decimal('0')) for n in notes)


class OrderListCreateView(generics.ListCreateAPIView):
    """Students place an order from their bag and see their own order history."""
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Order.objects.filter(user=self.request.user).prefetch_related('items')

    def create(self, request, *args, **kwargs):
        # Prefer note_ids sent by the client (the bag the user actually sees);
        # fall back to the server-side bag. This avoids depending on perfect
        # bag sync to record an order.
        note_ids = request.data.get('note_ids')
        if note_ids:
            notes = list(Note.objects.filter(pk__in=note_ids).select_related('course'))
        else:
            notes = [b.note for b in
                     BagItem.objects.filter(user=request.user).select_related('note__course')]
        if not notes:
            return Response({'detail': 'No items to order.'}, status=status.HTTP_400_BAD_REQUEST)

        # Optional discount code — always re-validate server-side so it can't be forged.
        raw_code = request.data.get('discount_code')
        code_obj = None
        if raw_code and str(raw_code).strip():
            # Checked against this basket, so a minimum spend is enforced on the
            # server too — not only in the checkout screen that offered it.
            code_obj, err = _resolve_discount(raw_code, request.user,
                                              _bag_subtotal(request, notes))
            if err:
                return Response({'detail': err}, status=status.HTTP_400_BAD_REQUEST)

        # Short reference the student sees in the checkout / WhatsApp message.
        # Generated client-side so the exact code is in the message they send us;
        # we just store it so it shows on the matching admin order.
        code = (str(request.data.get('code') or '')).strip().upper()[:12]

        with transaction.atomic():
            # File the order under the term that's running now. Stamped once, at
            # checkout, and never moved — so a closed term's numbers stay put.
            order = Order.objects.create(user=request.user, status='pending', code=code,
                                         semester=Semester.current())
            subtotal = Decimal('0')
            for n in notes:
                OrderItem.objects.create(
                    order=order, note=n,
                    course_name=n.course.name if n.course else '',
                    chapter_number=str(n.chapter_number),
                    chapter_title=n.chapter_title,
                    price=n.price,
                )
                subtotal += n.price

            discount_amount = code_obj.discount_for(subtotal) if code_obj else Decimal('0')
            # Kept for the receipt and for older code paths: a flat-amount code
            # has no percent of its own, so record the share it worked out to.
            if code_obj and code_obj.kind == DiscountCode.PERCENT:
                percent = code_obj.percent
            elif discount_amount and subtotal:
                percent = int((discount_amount * 100 / subtotal).to_integral_value())
            else:
                percent = 0

            order.subtotal = subtotal
            order.discount_percent = percent
            order.discount_amount = discount_amount
            order.discount_code = code_obj.code if code_obj else ''
            order.total = subtotal - discount_amount
            order.save(update_fields=['subtotal', 'discount_percent', 'discount_amount',
                                      'discount_code', 'total'])

            # Lock the code to this student (released if the order is cancelled).
            if code_obj:
                DiscountRedemption.objects.create(code=code_obj, user=request.user, order=order)

            # The bag has become an order — clear it.
            BagItem.objects.filter(user=request.user).delete()

        _alert_admin_of_activity('order', request.user, order)
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)


class AdminOrderListView(generics.ListAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsAdmin]

    def get_queryset(self):
        _cancel_stale_pending_orders()
        qs = Order.objects.select_related('user').prefetch_related('items')
        st = self.request.query_params.get('status')
        if st:
            qs = qs.filter(status=st)
        return qs


class AdminOrderDetailView(APIView):
    """Admin updates an order's status. Marking it 'paid' grants access to every
    note in the order in one step (idempotent)."""
    permission_classes = [IsAdmin]

    def patch(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        new_status = request.data.get('status')
        ref = request.data.get('note')
        if ref is not None:
            order.note = ref

        if new_status == 'paid' and order.status != 'paid':
            with transaction.atomic():
                # One shared calculation, so the frozen price, the receipt, the
                # Insights revenue and the workbook can't drift apart — and so a
                # flat 'BD 1 off' lands correctly across several chapters.
                nets = order.line_nets()
                for item in order.items.all():
                    if item.note_id:
                        # The order's own term, not today's — marking an old order
                        # paid must not move it into the current one. The price is
                        # what was actually paid for this line, discount taken off.
                        paid = nets.get(item.pk, item.price)
                        Access.objects.get_or_create(
                            user=order.user, note_id=item.note_id,
                            defaults={'granted_by': request.user,
                                      'semester': order.semester,
                                      'price': paid},
                        )
                order.status = 'paid'
                order.paid_at = timezone.now()
                order.save()
            # Access is now granted — email the student their chapters are unlocked.
            # Best-effort and only on the pending→paid transition (the guard above),
            # so re-saving a paid order never re-sends. Never blocks the admin action.
            try:
                emails.send_order_paid_email(order)
            except Exception:
                pass
        elif new_status in ('pending', 'cancelled'):
            order.status = new_status
            # Cancelling frees up any discount code so the student can use it again.
            if new_status == 'cancelled':
                DiscountRedemption.objects.filter(order=order).delete()
            order.save()
        else:
            order.save()

        return Response(OrderSerializer(order).data)


# ── Admin: Send support email ─────────────────────────────────────────────────

class AdminSendEmailView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        user_id = request.data.get('user_id')
        subject = (request.data.get('subject') or '').strip()
        message = (request.data.get('message') or '').strip()

        if not user_id or not subject or not message:
            return Response({'detail': 'user_id, subject and message are required.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            recipient = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)

        from .emails import send_support_email
        send_support_email(recipient.email, recipient.name, subject, message)
        return Response({'detail': 'Email sent.'})


class AdminBroadcastEmailView(APIView):
    """Send one email to every active student in a single click."""
    permission_classes = [IsAdmin]

    def post(self, request):
        subject = (request.data.get('subject') or '').strip()
        message = (request.data.get('message') or '').strip()

        if not subject or not message:
            return Response({'detail': 'subject and message are required.'}, status=status.HTTP_400_BAD_REQUEST)

        students = (User.objects.filter(role='student', is_active=True, marketing_opt_out=False)
                    .exclude(email=''))
        from .emails import send_support_email
        sent = 0
        for s in students:
            send_support_email(s.email, s.name, subject, message)
            sent += 1
        return Response({'detail': f'Broadcast queued to {sent} student{"" if sent == 1 else "s"}.', 'count': sent})


# ── Campaigns ─────────────────────────────────────────────────────────────────

def _campaign_json(c, with_recipients=True):
    from . import campaigns
    t = campaigns.TEMPLATES.get(c.kind)
    data = {
        'id': c.id, 'kind': c.kind, 'title': t.title if t else c.get_kind_display(),
        'percent': c.percent, 'filters': c.filters or {},
        'course_id': c.course_id, 'course_name': c.course.name if c.course_id else '',
        'valid_until': c.valid_until, 'valid_until_text': campaigns.until_text(c.valid_until),
        'created_at': c.created_at, 'stats': campaigns.stats(c),
    }
    if with_recipients:
        used = set(DiscountRedemption.objects.filter(
            code__campaign_recipient__campaign=c).exclude(order__status='cancelled')
            .values_list('code_id', flat=True))
        data['recipients'] = [{
            'id': r.user_id, 'name': r.user.name, 'email': r.user.email,
            'phone': r.user.phone, 'segment': r.segment, 'course': r.course,
            'detail': r.detail, 'code': r.code.code if r.code else '',
            'emailed_at': r.emailed_at, 'email_error': r.email_error,
            'opted_out': r.user.marketing_opt_out,
            'used': bool(r.code_id and r.code_id in used),
        } for r in c.recipients.select_related('user', 'code')]
    return data


class AdminCampaignTemplatesView(APIView):
    """The ready-made campaigns, each with how many students it reaches right
    now — worked out fresh on every visit."""
    permission_classes = [IsAdmin]

    def get(self, request):
        from . import campaigns
        return Response([{
            'kind': t.kind, 'title': t.title, 'who': t.who,
            'percent': t.percent, 'days': t.days, 'count': campaigns.count(t.kind),
            'planner': t.planner,
        } for t in campaigns.TEMPLATES.values()])


class AdminExamScheduleView(APIView):
    """An exam campaign's plan (?kind=finals or midterms): the current period,
    every course with an exam in it, when its 'complete the set' email is due,
    how many students own part of it right now, and what its campaign did if
    already sent this period. period is null when there are no dates yet."""
    permission_classes = [IsAdmin]

    def get(self, request):
        from . import campaigns
        kind = request.query_params.get('kind', Campaign.FINALS)
        if kind not in campaigns.EXAM_KINDS:
            return Response({'detail': 'Unknown exam campaign.'}, status=status.HTTP_400_BAD_REQUEST)
        today = timezone.localdate()
        period = campaigns.exam_period(kind)
        rows = []
        for r in campaigns.exam_schedule(kind, today):
            c = r['campaign']
            rows.append({
                'course_id': r['course'].pk, 'course': r['course'].name,
                'first_exam': r['first_exam'], 'last_exam': r['last_exam'],
                'send_on': r['send_on'], 'partial': r['partial'], 'state': r['state'],
                'campaign': ({'id': c.id, 'created_at': c.created_at, 'stats': campaigns.stats(c)}
                             if c else None),
            })
        return Response({
            'kind': kind, 'today': today,
            'period': ({'name': period['name'], 'percent': period['percent'],
                        'lead_days': period['lead_days']} if period else None),
            'courses': rows,
        })


class AdminCampaignKindView(APIView):
    """One ready-made campaign.

    GET: who it would reach now with the chosen options (?percent, days,
    years=1|2|unknown, colleges=A|B, skip_previous=1), how that group splits
    by year and college, and the email as students will see it.
    POST: make it — a personal code each — and send, with the same options
    in the body."""
    permission_classes = [IsAdmin]

    def _kind(self, kind):
        from . import campaigns
        if kind not in campaigns.TEMPLATES:
            from django.http import Http404
            raise Http404
        return campaigns.TEMPLATES[kind]

    def get(self, request, kind='winback'):
        from . import campaigns
        t = self._kind(kind)
        try:
            opts = campaigns.clean_options(kind, request.query_params)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        rows, facts = campaigns.audience(kind, opts)
        until = campaigns.until_text(
            campaigns.exam_valid_until(opts['course'], kind) if kind in campaigns.EXAM_KINDS
            else campaigns.valid_until(opts['days']))
        counts = Counter(r['segment'] for r in rows)
        previews = {}
        for seg in dict.fromkeys(r['segment'] for r in rows):
            if seg == CampaignRecipient.CANCELLED:
                continue     # not emailed: WhatsApp
            sample = next(r for r in rows if r['segment'] == seg)
            mail = campaigns.render_email(kind, sample['user'].name, seg, sample['course'],
                                          sample['detail'], f'{t.prefix}-XXXXX',
                                          opts['percent'], until, '#', '#')
            previews[seg] = {'to': sample['user'].name, **mail}
        return Response({
            'kind': kind, 'title': t.title, 'who': t.who,
            'course_id': opts['course'].pk if opts['course'] else None,
            'course_name': opts['course'].name if opts['course'] else '',
            'percent': opts['percent'], 'days': opts['days'],
            'default_percent': (campaigns.exam_period(kind)['percent']
                                if kind in campaigns.EXAM_KINDS else t.percent),
            'default_days': t.days,
            'valid_until_text': until,
            'counts': {k: counts.get(k, 0) for k in (
                ('previewed', 'cold', 'cancelled') if kind == Campaign.WINBACK else ('main',))},
            'total': len(rows), 'facts': facts, 'opted_out': campaigns.opted_out_count(),
            'audience': [{'id': r['user'].pk, 'name': r['user'].name, 'email': r['user'].email,
                          'phone': r['user'].phone, 'college': r['user'].college,
                          'year': r['year'], 'segment': r['segment'],
                          'course': r['course'], 'detail': r['detail']} for r in rows],
            'previews': previews,
        })

    def post(self, request, kind='winback'):
        from . import campaigns
        self._kind(kind)
        try:
            opts = campaigns.clean_options(kind, request.data)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        # A double click must not make a second campaign a moment later.
        recent = Campaign.objects.filter(kind=kind,
                                         created_at__gte=timezone.now() - timedelta(minutes=2))
        if kind in campaigns.EXAM_KINDS:
            recent = recent.filter(course=opts['course'])   # other courses may go meanwhile
        if recent.exists():
            return Response({'detail': 'This campaign was just sent. Give it a minute, then refresh.'},
                            status=status.HTTP_409_CONFLICT)
        campaign = campaigns.create(kind, request.user, opts)
        if campaign is None:
            return Response({'detail': 'Nobody matches this campaign right now.'},
                            status=status.HTTP_400_BAD_REQUEST)
        result = campaigns.send_pending(campaign)
        return Response({**result, 'campaign': _campaign_json(campaign)},
                        status=status.HTTP_201_CREATED)


class AdminCampaignListView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response([_campaign_json(c) for c in Campaign.objects.all()])


class AdminCampaignSendView(APIView):
    """Send the campaign email to whoever has not had it yet — after a failure,
    the rest. Never mails anyone twice."""
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        from . import campaigns
        campaign = get_object_or_404(Campaign, pk=pk)
        result = campaigns.send_pending(campaign)
        return Response({**result, 'campaign': _campaign_json(campaign)})


_UNSUB_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{title}</title>
<style>body{{font:16px/1.6 -apple-system,system-ui,sans-serif;color:#3b2f2a;background:#fbf7f3;
margin:0;padding:56px 24px;text-align:center}}h1{{font-size:22px;margin:0 0 8px}}p{{margin:0 0 22px;color:#6b5f58}}
a{{display:inline-block;padding:10px 22px;border-radius:999px;background:#5c4033;color:#fbf7f3;text-decoration:none;font-weight:700}}</style>
<h1>{title}</h1><p>{body}</p><a href="{site}">Back to Notati</a>"""


class UnsubscribeView(APIView):
    """The 'Stop sending me offers' link in campaign emails. A GET from the
    link and a one-click POST from the mail app both work. Mail about the
    student's own orders and chapters is not affected."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def _handle(self, request):
        from . import campaigns
        site = getattr(settings, 'SITE_URL', '') or 'https://notati.app'
        user = campaigns.user_from_unsubscribe_token(request.query_params.get('t'))
        if user is None:
            page = _UNSUB_PAGE.format(title='This link did not work',
                                      body='It may have been copied incompletely. '
                                           'Reply to any Notati email and we will take you off the list.',
                                      site=site)
            return HttpResponse(page, status=400)
        if not user.marketing_opt_out:
            user.marketing_opt_out = True
            user.save(update_fields=['marketing_opt_out'])
        page = _UNSUB_PAGE.format(title='You will not get offers from us again',
                                  body='We will still email you about your own orders and chapters.',
                                  site=site)
        return HttpResponse(page)

    def get(self, request):
        return self._handle(request)

    def post(self, request):
        return self._handle(request)


# ── Discount codes ────────────────────────────────────────────────────────────

class DiscountValidateView(APIView):
    """A student checks a code before checkout.

    Answers with the money it takes off *this* basket, because a flat-amount
    code and a minimum spend can only be judged against a real subtotal — and
    because the student should see dinars, not arithmetic."""
    permission_classes = [IsAuthenticated]
    throttle_scope = 'discount'

    def post(self, request):
        subtotal = _bag_subtotal(request)
        code_obj, err = _resolve_discount(request.data.get('code'), request.user, subtotal)
        if err:
            return Response({'valid': False, 'detail': err}, status=status.HTTP_400_BAD_REQUEST)
        off = code_obj.discount_for(subtotal)
        return Response({
            'valid': True,
            'code': code_obj.code,
            'kind': code_obj.kind,
            'percent': code_obj.percent,
            'amount': f'{code_obj.amount:.3f}',
            'label': code_obj.label,
            'subtotal': f'{subtotal:.3f}',
            'discount': f'{off:.3f}',            # what comes off this basket
            'total': f'{subtotal - off:.3f}',
        })


class AdminDiscountListCreateView(generics.ListCreateAPIView):
    # A campaign makes one code per student; those are listed with their
    # campaign, or this list would drown in sixty near-identical rows.
    queryset = DiscountCode.objects.filter(campaign_recipient__isnull=True)
    serializer_class = DiscountCodeSerializer
    permission_classes = [IsAdmin]


class AdminDiscountDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = DiscountCode.objects.all()
    serializer_class = DiscountCodeSerializer
    permission_classes = [IsAdmin]
