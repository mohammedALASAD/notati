import time
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from . import pdfutils, verification
from .models import (User, Course, Note, NoteFile, Access, BagItem, VerificationCode,
                     Order, OrderItem, DiscountCode, DiscountRedemption, Upload,
                     UploadFile, Semester, DownloadLog, Testimonial, Campaign,
                     CampaignRecipient)
from .serializers import NoteSerializer, RegisterSerializer


def _value_of(wb, cell):
    """Resolve a 'Total value of copies sold' cell.

    Since the value row became a formula — the hand-kept figure plus a SUMIF
    over the ledger — a test can't just read a number. This follows the formula
    to the ledger rows it points at and adds them up, so it also proves the
    ranges are right. A plain number (no sales yet) is returned as-is."""
    import re as _re
    if not isinstance(cell, str):
        return float(cell or 0)
    m = _re.fullmatch(
        r"=(?:(?P<fixed>[\d.]+)\+)?SUMIF\('Sales ledger'!\$G\$2:\$G\$(?P<last>\d+),"
        r'"(?P<name>[^"]+)",\'Sales ledger\'!\$K\$2:\$K\$(?P=last)\)', cell)
    assert m, f'unexpected value formula: {cell!r}'
    ws = wb['Sales ledger']
    total = float(m['fixed'] or 0)
    for r in range(2, int(m['last']) + 1):
        if ws.cell(row=r, column=7).value == m['name']:
            total += float(ws.cell(row=r, column=11).value or 0)
    return round(total, 3)


def _make_pdf(pages=3):
    """Return bytes of a simple multi-page PDF for testing."""
    buf = BytesIO()
    c = canvas.Canvas(buf)
    for i in range(pages):
        c.drawString(100, 700, f'Page {i + 1} body text')
        c.showPage()
    c.save()
    return buf.getvalue()


def _page_text(content):
    return '\n'.join(p.extract_text() or '' for p in PdfReader(BytesIO(content)).pages)


def _serialize_note(note, user=None):
    """Run NoteSerializer with a request context authenticated as `user`
    (a guest, with no account, when None)."""
    from django.contrib.auth.models import AnonymousUser
    request = APIRequestFactory().get('/api/notes/')
    if user is not None:
        force_authenticate(request, user=user)
    request.user = user if user is not None else AnonymousUser()
    return NoteSerializer(note, context={'request': request}).data


class FileAccessGatingTests(TestCase):
    """A paid note must never leak its download URL to a user without access."""

    def setUp(self):
        self.course = Course.objects.create(name='ITIS103')
        self.paid = Note.objects.create(
            course=self.course, chapter_number=1,
            chapter_title='Paid chapter', price=Decimal('2.000'),
        )
        NoteFile.objects.create(
            note=self.paid, label='Lecture',
            file=SimpleUploadedFile('lec.pdf', b'%PDF-1.4 fake'),
        )
        self.free = Note.objects.create(
            course=self.course, chapter_number=2,
            chapter_title='Free chapter', price=Decimal('0'),
        )
        NoteFile.objects.create(
            note=self.free, label='Free lecture',
            file=SimpleUploadedFile('free.pdf', b'%PDF-1.4 fake'),
        )
        self.buyer = User.objects.create_user('buyer@x.com', 'pw', name='Buyer')
        self.stranger = User.objects.create_user('stranger@x.com', 'pw', name='Stranger')
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        Access.objects.create(user=self.buyer, note=self.paid)

    def test_stranger_gets_no_url_for_paid_note(self):
        data = _serialize_note(self.paid, self.stranger)
        self.assertFalse(data['has_access'])
        self.assertIsNone(data['files'][0]['file_url'])
        # Metadata (id/label/filename) is still present so the UI can list it.
        self.assertEqual(data['files'][0]['label'], 'Lecture')

    def test_buyer_gets_no_direct_url_for_paid_note(self):
        # A buyer has access but must download through the fingerprinting proxy,
        # so the direct Cloudinary URL is withheld even though has_access is true.
        data = _serialize_note(self.paid, self.buyer)
        self.assertTrue(data['has_access'])
        self.assertIsNone(data['files'][0]['file_url'])

    def test_admin_gets_url_for_paid_note(self):
        data = _serialize_note(self.paid, self.admin)
        self.assertIsNotNone(data['files'][0]['file_url'])

    def test_anyone_gets_url_for_free_note(self):
        data = _serialize_note(self.free, self.stranger)
        self.assertIsNotNone(data['files'][0]['file_url'])


class PasswordPolicyTests(TestCase):
    def test_short_password_rejected(self):
        s = RegisterSerializer(data={'email': 'a@b.com', 'name': 'A', 'password': 'abc12'})
        self.assertFalse(s.is_valid())
        self.assertIn('password', s.errors)

    def test_common_password_rejected(self):
        s = RegisterSerializer(data={'email': 'a@b.com', 'name': 'A', 'password': 'password'})
        self.assertFalse(s.is_valid())
        self.assertIn('password', s.errors)

    def test_strong_password_accepted(self):
        s = RegisterSerializer(data={'email': 'a@b.com', 'name': 'A',
                                     'password': 'Tr0ub4dour!', 'phone': '33112233'})
        self.assertTrue(s.is_valid(), s.errors)


class PdfSampleTests(TestCase):
    def test_sample_keeps_clear_pages_and_blurs_the_rest(self):
        out = pdfutils.sample_pdf(_make_pdf(6))
        text = _page_text(out)
        # 2 clear + up to 6 blurred → all 6 pages present
        self.assertEqual(len(PdfReader(BytesIO(out)).pages), 6)
        # opening pages stay readable
        self.assertIn('Page 1 body text', text)
        # a hidden page's real text is gone (it's now a blurred image)
        self.assertNotIn('Page 4 body text', text)
        # blurred pages carry the upsell
        self.assertIn('Purchase to unlock', text)

    def test_sample_caps_total_pages(self):
        # 2 clear + 6 blurred max = 8, even for a long note
        out = pdfutils.sample_pdf(_make_pdf(40))
        self.assertEqual(len(PdfReader(BytesIO(out)).pages), 8)

    def test_short_note_never_shows_every_page(self):
        out = pdfutils.sample_pdf(_make_pdf(2))
        text = _page_text(out)
        self.assertNotIn('Page 2 body text', text)   # last page hidden
        self.assertIn('Purchase to unlock', text)


class SampleEndpointTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(name='ITIS103')
        self.note = Note.objects.create(
            course=self.course, chapter_number=1,
            chapter_title='Paid', price=Decimal('2.000'),
        )
        self.nf = NoteFile.objects.create(
            note=self.note, file=SimpleUploadedFile('f.pdf', _make_pdf(6)),
        )

    def test_sample_is_public(self):
        resp = APIClient().get(f'/api/note-files/{self.nf.id}/sample/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        text = _page_text(resp.content)
        self.assertIn('Page 1 body text', text)
        self.assertNotIn('Page 4 body text', text)


class OrderFlowTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(name='ITIS103')
        self.n1 = Note.objects.create(course=self.course, chapter_number=1,
                                      chapter_title='Ch1', price=Decimal('2.000'))
        self.n2 = Note.objects.create(course=self.course, chapter_number=2,
                                      chapter_title='Ch2', price=Decimal('3.000'))
        self.student = User.objects.create_user('s@x.com', 'pw', name='S')
        self.admin = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        BagItem.objects.create(user=self.student, note=self.n1)
        BagItem.objects.create(user=self.student, note=self.n2)

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_place_order_from_bag_clears_bag(self):
        resp = self._client(self.student).post('/api/orders/')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['status'], 'pending')
        self.assertEqual(Decimal(resp.data['total']), Decimal('5.000'))
        self.assertEqual(resp.data['item_count'], 2)
        self.assertEqual(BagItem.objects.filter(user=self.student).count(), 0)

    def test_empty_bag_is_rejected(self):
        BagItem.objects.filter(user=self.student).delete()
        resp = self._client(self.student).post('/api/orders/')
        self.assertEqual(resp.status_code, 400)

    def test_order_from_explicit_note_ids(self):
        # Even with an empty server bag, an order can be placed from note_ids.
        BagItem.objects.filter(user=self.student).delete()
        resp = self._client(self.student).post(
            '/api/orders/', {'note_ids': [self.n1.id, self.n2.id]}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['item_count'], 2)
        self.assertEqual(Decimal(resp.data['total']), Decimal('5.000'))

    def test_admin_mark_paid_grants_access_to_all_items(self):
        order_id = self._client(self.student).post('/api/orders/').data['id']
        self.assertFalse(Access.objects.filter(user=self.student, note=self.n1).exists())
        resp = self._client(self.admin).patch(
            f'/api/admin/orders/{order_id}/', {'status': 'paid'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['status'], 'paid')
        self.assertIsNotNone(resp.data['paid_at'])
        self.assertTrue(Access.objects.filter(user=self.student, note=self.n1).exists())
        self.assertTrue(Access.objects.filter(user=self.student, note=self.n2).exists())

    def test_students_cannot_see_admin_orders(self):
        resp = self._client(self.student).get('/api/admin/orders/')
        self.assertEqual(resp.status_code, 403)

    def test_order_stores_and_returns_code(self):
        resp = self._client(self.student).post(
            '/api/orders/', {'code': 'ab12cd'}, format='json')
        self.assertEqual(resp.status_code, 201)
        # Stored upper-cased so it matches the code the student sends on WhatsApp.
        self.assertEqual(resp.data['code'], 'AB12CD')

    def test_stale_pending_orders_auto_cancel_on_admin_load(self):
        from django.utils import timezone
        from datetime import timedelta
        order_id = self._client(self.student).post('/api/orders/').data['id']
        # Backdate it past the stale window.
        Order.objects.filter(pk=order_id).update(
            created_at=timezone.now() - timedelta(days=4))
        # Admin loading the orders list triggers the lazy cleanup.
        self._client(self.admin).get('/api/admin/orders/')
        self.assertEqual(Order.objects.get(pk=order_id).status, 'cancelled')

    def test_recent_pending_orders_are_not_cancelled(self):
        order_id = self._client(self.student).post('/api/orders/').data['id']
        self._client(self.admin).get('/api/admin/orders/')
        self.assertEqual(Order.objects.get(pk=order_id).status, 'pending')


class EmailVerificationTests(TestCase):
    def setUp(self):
        cache.clear()  # reset throttle counters between tests

    def _register(self, email='new@x.com', extra=None):
        captured = {}
        def fake_send(user, code, purpose):
            captured['code'] = code
            captured['purpose'] = purpose
        payload = {'name': 'New', 'email': email, 'password': 'Tr0ub4dour!', 'phone': '33112233'}
        if extra:
            payload.update(extra)
        with patch('api.views.emails.send_code_email', side_effect=fake_send):
            resp = APIClient().post('/api/auth/register/', payload, format='json')
        return resp, captured

    def test_register_creates_inactive_account(self):
        resp, _ = self._register()
        self.assertEqual(resp.status_code, 201)
        self.assertNotIn('access', resp.data)
        u = User.objects.get(email='new@x.com')
        self.assertFalse(u.is_active)
        self.assertEqual(u.phone, '33112233')

    def test_inactive_account_cannot_login(self):
        self._register()
        login = APIClient().post('/api/auth/login/',
                                 {'email': 'new@x.com', 'password': 'Tr0ub4dour!'}, format='json')
        self.assertNotEqual(login.status_code, 200)

    def test_verify_activates_and_returns_tokens(self):
        _, cap = self._register()
        v = APIClient().post('/api/auth/verify/',
                             {'email': 'new@x.com', 'code': cap['code']}, format='json')
        self.assertEqual(v.status_code, 200)
        self.assertIn('access', v.data)
        self.assertTrue(User.objects.get(email='new@x.com').is_active)

    def test_verify_wrong_code_fails(self):
        self._register()
        v = APIClient().post('/api/auth/verify/',
                             {'email': 'new@x.com', 'code': '000000'}, format='json')
        self.assertEqual(v.status_code, 400)
        self.assertFalse(User.objects.get(email='new@x.com').is_active)

    def test_phone_is_required(self):
        resp = APIClient().post('/api/auth/register/',
                                {'name': 'X', 'email': 'np@x.com', 'password': 'Tr0ub4dour!'}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_cleanup_removes_expired_unverified(self):
        u = User.objects.create_user('old@x.com', 'pw', name='Old', is_active=False)
        VerificationCode.objects.create(user=u, purpose='activate', code_hash='x',
                                        expires_at=timezone.now() - timedelta(minutes=1))
        verification.cleanup_unverified()
        self.assertFalse(User.objects.filter(email='old@x.com').exists())

    def test_cleanup_keeps_valid_pending(self):
        self._register()  # fresh code valid for 5 min
        verification.cleanup_unverified()
        self.assertTrue(User.objects.filter(email='new@x.com').exists())

    def test_password_reset_flow(self):
        User.objects.create_user('r@x.com', 'OldPass123!', name='R')  # active
        captured = {}
        with patch('api.views.emails.send_code_email',
                   side_effect=lambda user, code, purpose: captured.update(code=code)):
            APIClient().post('/api/auth/password/forgot/', {'email': 'r@x.com'}, format='json')
        resp = APIClient().post('/api/auth/password/reset/', {
            'email': 'r@x.com', 'code': captured['code'], 'new_password': 'Br4ndNew!!'
        }, format='json')
        self.assertEqual(resp.status_code, 200)
        login = APIClient().post('/api/auth/login/',
                                 {'email': 'r@x.com', 'password': 'Br4ndNew!!'}, format='json')
        self.assertEqual(login.status_code, 200)


class BroadcastEmailTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.s1 = User.objects.create_user('s1@x.com', 'pw', name='S1')          # active student
        self.s2 = User.objects.create_user('s2@x.com', 'pw', name='S2')          # active student
        User.objects.create_user('inactive@x.com', 'pw', name='S3', is_active=False)  # excluded

    def _admin(self):
        c = APIClient()
        c.force_authenticate(self.admin)
        return c

    def test_broadcast_sends_to_active_students_only(self):
        sent = []
        with patch('api.emails.send_support_email',
                   side_effect=lambda email, name, subject, message: sent.append(email)):
            resp = self._admin().post('/api/admin/broadcast-email/',
                                      {'subject': 'Hi', 'message': 'Welcome'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['count'], 2)
        self.assertCountEqual(sent, ['s1@x.com', 's2@x.com'])

    def test_broadcast_requires_subject_and_message(self):
        resp = self._admin().post('/api/admin/broadcast-email/', {'subject': 'Hi'}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_students_cannot_broadcast(self):
        resp = APIClient()
        resp.force_authenticate(self.s1)
        r = resp.post('/api/admin/broadcast-email/',
                      {'subject': 'Hi', 'message': 'x'}, format='json')
        self.assertEqual(r.status_code, 403)


class DiscountCodeTests(TestCase):
    def setUp(self):
        cache.clear()  # reset throttle counters
        self.course = Course.objects.create(name='ITIS103')
        self.n1 = Note.objects.create(course=self.course, chapter_number=1,
                                      chapter_title='Ch1', price=Decimal('2.000'))
        self.n2 = Note.objects.create(course=self.course, chapter_number=2,
                                      chapter_title='Ch2', price=Decimal('3.000'))
        self.student = User.objects.create_user('s@x.com', 'pw', name='S')
        self.other   = User.objects.create_user('o@x.com', 'pw', name='O')
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.code = DiscountCode.objects.create(code='SAVE20', percent=20, active=True)

    def _c(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def _order(self, user, code='SAVE20', ids=None):
        body = {'note_ids': ids if ids is not None else [self.n1.id, self.n2.id]}
        if code is not None:
            body['discount_code'] = code
        return self._c(user).post('/api/orders/', body, format='json')

    def test_valid_code_discounts_total_and_records(self):
        resp = self._order(self.student)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Decimal(resp.data['subtotal']), Decimal('5.000'))
        self.assertEqual(resp.data['discount_percent'], 20)
        self.assertEqual(resp.data['discount_code'], 'SAVE20')
        self.assertEqual(Decimal(resp.data['total']), Decimal('4.000'))  # 5 - 20%
        self.assertTrue(DiscountRedemption.objects.filter(code=self.code, user=self.student).exists())

    def test_case_insensitive_code(self):
        resp = self._order(self.student, code='save20')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['discount_code'], 'SAVE20')

    def test_unknown_code_rejected(self):
        resp = self._order(self.student, code='NOPE')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(Order.objects.filter(user=self.student).exists())

    def test_once_per_student(self):
        self.assertEqual(self._order(self.student).status_code, 201)
        # Second order with the same code is blocked for the same student.
        second = self._order(self.student)
        self.assertEqual(second.status_code, 400)
        # A different student can still use it.
        self.assertEqual(self._order(self.other).status_code, 201)

    def test_cancel_frees_the_code(self):
        order_id = self._order(self.student).data['id']
        self.assertEqual(self._order(self.student).status_code, 400)  # locked
        # Admin cancels -> redemption released.
        self._c(self.admin).patch(f'/api/admin/orders/{order_id}/',
                                  {'status': 'cancelled'}, format='json')
        self.assertFalse(DiscountRedemption.objects.filter(user=self.student).exists())
        self.assertEqual(self._order(self.student).status_code, 201)

    def test_expired_code_rejected(self):
        self.code.valid_until = timezone.now() - timedelta(minutes=1)
        self.code.save()
        self.assertEqual(self._order(self.student).status_code, 400)

    def test_not_yet_active_code_rejected(self):
        self.code.valid_from = timezone.now() + timedelta(days=1)
        self.code.save()
        self.assertEqual(self._order(self.student).status_code, 400)

    def test_inactive_code_rejected(self):
        self.code.active = False
        self.code.save()
        self.assertEqual(self._order(self.student).status_code, 400)

    def test_max_uses_cap(self):
        self.code.max_uses = 1
        self.code.save()
        self.assertEqual(self._order(self.student).status_code, 201)
        self.assertEqual(self._order(self.other).status_code, 400)  # cap reached

    def test_order_without_code_is_full_price(self):
        resp = self._order(self.student, code=None)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['discount_percent'], 0)
        self.assertEqual(Decimal(resp.data['total']), Decimal('5.000'))

    def test_validate_endpoint(self):
        resp = self._c(self.student).post('/api/discount/validate/', {'code': 'SAVE20'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data['valid'])
        self.assertEqual(resp.data['percent'], 20)

    def test_validate_rejects_used_code(self):
        self._order(self.student)
        resp = self._c(self.student).post('/api/discount/validate/', {'code': 'SAVE20'}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.data['valid'])

    def test_admin_can_create_student_cannot(self):
        ok = self._c(self.admin).post('/api/admin/discounts/',
                                      {'code': 'new10', 'percent': 10}, format='json')
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.data['code'], 'NEW10')  # uppercased
        forbidden = self._c(self.student).post('/api/admin/discounts/',
                                               {'code': 'X20', 'percent': 20}, format='json')
        self.assertEqual(forbidden.status_code, 403)

    def test_admin_rejects_bad_percent(self):
        resp = self._c(self.admin).post('/api/admin/discounts/',
                                        {'code': 'BAD', 'percent': 150}, format='json')
        self.assertEqual(resp.status_code, 400)


class SalesDiscountTests(TestCase):
    """The sales view must report revenue net of discounts and flag discounted sales."""
    def setUp(self):
        cache.clear()
        self.course = Course.objects.create(name='ITIS103')
        self.n1 = Note.objects.create(course=self.course, chapter_number=1,
                                      chapter_title='Ch1', price=Decimal('2.000'))
        self.n2 = Note.objects.create(course=self.course, chapter_number=2,
                                      chapter_title='Ch2', price=Decimal('3.000'))
        self.student = User.objects.create_user('s@x.com', 'pw', name='S')
        self.full    = User.objects.create_user('f@x.com', 'pw', name='F')
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        DiscountCode.objects.create(code='HALF', percent=50, active=True)

    def _c(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _paid_order(self, user, ids, code=None):
        body = {'note_ids': ids}
        if code:
            body['discount_code'] = code
        oid = self._c(user).post('/api/orders/', body, format='json').data['id']
        self._c(self.admin).patch(f'/api/admin/orders/{oid}/', {'status': 'paid'}, format='json')

    def test_revenue_is_net_of_discount(self):
        # Student buys both notes (BD5) with 50% off -> paid BD2.5
        self._paid_order(self.student, [self.n1.id, self.n2.id], code='HALF')
        # Another student buys n1 at full price (BD2)
        self._paid_order(self.full, [self.n1.id])

        data = self._c(self.admin).get('/api/admin/sales/').data
        # Net revenue: discounted 2.5 + full 2.0 = 4.5 (gross would be 7.0)
        self.assertEqual(Decimal(data['total_revenue']), Decimal('4.500'))
        self.assertEqual(Decimal(data['total_gross_revenue']), Decimal('7.000'))
        self.assertEqual(data['total_sales'], 3)
        self.assertEqual(data['total_discounted_sales'], 2)

        row1 = next(r for r in data['rows'] if r['id'] == self.n1.id)
        # n1 sold twice: 1.0 (discounted) + 2.0 (full) = 3.0
        self.assertEqual(Decimal(row1['revenue']), Decimal('3.000'))
        self.assertEqual(row1['discounted_sales'], 1)
        self.assertEqual(row1['sales'], 2)

    def test_manual_access_counts_at_list_price(self):
        # A manual unlock (no order) should still count at full price, no discount flag.
        Access.objects.create(user=self.student, note=self.n1)
        data = self._c(self.admin).get('/api/admin/sales/').data
        row1 = next(r for r in data['rows'] if r['id'] == self.n1.id)
        self.assertEqual(Decimal(row1['revenue']), Decimal('2.000'))
        self.assertEqual(row1['discounted_sales'], 0)


class UnverifiedCleanupTriggerTests(TestCase):
    """Expired never-activated accounts get purged on login + admin user-list load,
    and are never shown in the admin users list."""
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        # An expired, never-activated student (code expired in the past).
        self.ghost = User.objects.create_user('ghost@x.com', 'pw', name='Ghost', is_active=False)
        VerificationCode.objects.create(user=self.ghost, purpose='activate', code_hash='x',
                                        expires_at=timezone.now() - timedelta(minutes=1))

    def test_admin_user_list_purges_and_hides_unverified(self):
        c = APIClient(); c.force_authenticate(self.admin)
        resp = c.get('/api/admin/users/')
        rows = resp.data['results'] if isinstance(resp.data, dict) else resp.data
        emails = [u['email'] for u in rows]
        self.assertNotIn('ghost@x.com', emails)
        self.assertFalse(User.objects.filter(email='ghost@x.com').exists())

    def test_login_purges_unverified(self):
        APIClient().post('/api/auth/login/',
                         {'email': 'admin@x.com', 'password': 'pw'}, format='json')
        self.assertFalse(User.objects.filter(email='ghost@x.com').exists())

    def test_fresh_unverified_is_kept_but_hidden(self):
        fresh = User.objects.create_user('fresh@x.com', 'pw', name='Fresh', is_active=False)
        VerificationCode.objects.create(user=fresh, purpose='activate', code_hash='x',
                                        expires_at=timezone.now() + timedelta(minutes=5))
        c = APIClient(); c.force_authenticate(self.admin)
        resp = c.get('/api/admin/users/')
        rows = resp.data['results'] if isinstance(resp.data, dict) else resp.data
        emails = [u['email'] for u in rows]
        self.assertNotIn('fresh@x.com', emails)           # hidden from admin list
        self.assertTrue(User.objects.filter(email='fresh@x.com').exists())  # but not deleted yet


class LeakTracingTests(TestCase):
    """Per-download fingerprinting: paid notes are stamped with a per-student code,
    each download is logged, and a code reverses back to the student."""

    def setUp(self):
        from .models import DownloadLog
        from . import tracing
        self.tracing = tracing
        self.DownloadLog = DownloadLog
        self.course = Course.objects.create(name='ITCY460')
        self.note = Note.objects.create(course=self.course, chapter_number=2,
                                        chapter_title='Risk framework', price=Decimal('1.500'))
        self.student = User.objects.create_user('stud@x.com', 'pw', name='Stud')
        self.admin = User.objects.create_user('adm@x.com', 'pw', name='Adm', role='admin')
        Access.objects.create(user=self.student, note=self.note)

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def test_code_is_deterministic_and_distinct(self):
        a1 = self.tracing.code_for(self.student.id, self.note.id)
        a2 = self.tracing.code_for(self.student.id, self.note.id)
        self.assertEqual(a1, a2)                                  # stable per (user, note)
        other = User.objects.create_user('o@x.com', 'pw', name='O')
        self.assertNotEqual(a1, self.tracing.code_for(other.id, self.note.id))

    def test_fingerprint_pdf_embeds_code_and_keeps_content(self):
        stamped = pdfutils.fingerprint_pdf(_make_pdf(3), 'ABC12XYZ')
        reader = PdfReader(BytesIO(stamped))
        self.assertEqual(len(reader.pages), 3)
        self.assertEqual(reader.metadata.get('/NotatiTrace'), 'ABC12XYZ')
        self.assertIn('Page 1 body text', _page_text(stamped))     # original kept
        self.assertIn('NT-ABC12XYZ', _page_text(stamped))          # code present

    def test_fingerprint_pdf_passes_through_non_pdf(self):
        junk = b'not a pdf'
        self.assertEqual(pdfutils.fingerprint_pdf(junk, 'X'), junk)

    def test_download_stamps_pdf_and_logs(self):
        pdf = _make_pdf(2)
        with patch('api.views._fetch_file_bytes', return_value=(pdf, 'application/pdf')):
            self.note.pdf_file = 'notes/x.pdf'      # truthy; bytes come from the mock
            self.note.save(update_fields=['pdf_file'])
            resp = self._client(self.student).get(f'/api/notes/{self.note.id}/download/')
        self.assertEqual(resp.status_code, 200)
        content = b''.join(resp.streaming_content) if resp.streaming else resp.content
        code = self.tracing.code_for(self.student.id, self.note.id)
        self.assertEqual(PdfReader(BytesIO(content)).metadata.get('/NotatiTrace'), code)
        log = self.DownloadLog.objects.get(user=self.student, note=self.note)
        self.assertEqual(log.code, code)

    def test_admin_download_is_not_stamped(self):
        pdf = _make_pdf(1)
        with patch('api.views._fetch_file_bytes', return_value=(pdf, 'application/pdf')):
            self.note.pdf_file = 'notes/x.pdf'
            self.note.save(update_fields=['pdf_file'])
            resp = self._client(self.admin).get(f'/api/notes/{self.note.id}/download/')
        content = b''.join(resp.streaming_content) if resp.streaming else resp.content
        self.assertIsNone(PdfReader(BytesIO(content)).metadata.get('/NotatiTrace') if PdfReader(BytesIO(content)).metadata else None)
        self.assertFalse(self.DownloadLog.objects.filter(user=self.admin).exists())

    def test_admin_trace_lookup(self):
        code = self.tracing.code_for(self.student.id, self.note.id)
        self.DownloadLog.objects.create(user=self.student, note=self.note, code=code, ip='1.2.3.4')
        resp = self._client(self.admin).get(f'/api/admin/trace/?code={code}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['matches']), 1)
        self.assertEqual(resp.data['matches'][0]['email'], 'stud@x.com')

    def test_trace_lookup_recomputes_without_log(self):
        code = self.tracing.code_for(self.student.id, self.note.id)
        matches = self.tracing.find_by_code(code)   # no DownloadLog rows exist
        self.assertTrue(any(m['user_id'] == self.student.id for m in matches))

    def test_trace_lookup_tolerates_on_page_prefix(self):
        # The on-page text reads "NT-<code>"; looking that up verbatim must work.
        code = self.tracing.code_for(self.student.id, self.note.id)
        matches = self.tracing.find_by_code(f'nt-{code.lower()}')
        self.assertTrue(any(m['user_id'] == self.student.id for m in matches))

    def test_students_cannot_use_trace_lookup(self):
        resp = self._client(self.student).get('/api/admin/trace/?code=ABC')
        self.assertEqual(resp.status_code, 403)

    def test_note_views_counts_opens_and_unique_students(self):
        other = User.objects.create_user('o2@x.com', 'pw', name='O2')
        # student opens twice, another student once → 3 opens, 2 students
        for u in (self.student, self.student, other):
            self.DownloadLog.objects.create(user=u, note=self.note,
                                            code=self.tracing.code_for(u.id, self.note.id))
        resp = self._client(self.admin).get('/api/admin/note-views/')
        self.assertEqual(resp.status_code, 200)
        row = next(r for r in resp.data if r['id'] == self.note.id)
        self.assertEqual(row['opens'], 3)
        self.assertEqual(row['students'], 2)
        self.assertFalse(row['is_free'])

    def test_students_cannot_use_note_views(self):
        resp = self._client(self.student).get('/api/admin/note-views/')
        self.assertEqual(resp.status_code, 403)

    def test_guest_open_of_free_note_is_logged_unstamped(self):
        free = Note.objects.create(course=self.course, chapter_number=9,
                                   chapter_title='Intro', price=Decimal('0'))
        pdf = _make_pdf(1)
        with patch('api.views._fetch_file_bytes', return_value=(pdf, 'application/pdf')):
            free.pdf_file = 'notes/free.pdf'
            free.save(update_fields=['pdf_file'])
            resp = APIClient().get(f'/api/notes/{free.id}/download/')   # no auth = guest
        self.assertEqual(resp.status_code, 200)
        log = self.DownloadLog.objects.get(note=free, user__isnull=True)
        self.assertEqual(log.code, '')                                  # no trace code for guests
        content = b''.join(resp.streaming_content) if resp.streaming else resp.content
        meta = PdfReader(BytesIO(content)).metadata
        self.assertIsNone(meta.get('/NotatiTrace') if meta else None)   # guest gets clean master

    def test_guest_cannot_open_paid_note_and_is_not_logged(self):
        pdf = _make_pdf(1)
        with patch('api.views._fetch_file_bytes', return_value=(pdf, 'application/pdf')):
            self.note.pdf_file = 'notes/x.pdf'
            self.note.save(update_fields=['pdf_file'])
            resp = APIClient().get(f'/api/notes/{self.note.id}/download/')   # paid, no auth
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(self.DownloadLog.objects.filter(user__isnull=True).exists())

    def test_note_views_days_filter_limits_to_recent_opens(self):
        # Two opens on the same chapter: one now, one 30 days ago.
        code = self.tracing.code_for(self.student.id, self.note.id)
        self.DownloadLog.objects.create(user=self.student, note=self.note, code=code)
        old = self.DownloadLog.objects.create(user=self.student, note=self.note, code=code)
        self.DownloadLog.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=30))

        all_time = self._client(self.admin).get('/api/admin/note-views/')
        self.assertEqual(next(r for r in all_time.data if r['id'] == self.note.id)['opens'], 2)

        week = self._client(self.admin).get('/api/admin/note-views/?days=7')
        # The 30-day-old open falls outside the window.
        self.assertEqual(next(r for r in week.data if r['id'] == self.note.id)['opens'], 1)

    def test_note_views_ignores_a_bad_days_value(self):
        self.DownloadLog.objects.create(
            user=self.student, note=self.note,
            code=self.tracing.code_for(self.student.id, self.note.id))
        resp = self._client(self.admin).get('/api/admin/note-views/?days=abc')
        self.assertEqual(resp.status_code, 200)   # falls back to all time, no crash
        self.assertEqual(next(r for r in resp.data if r['id'] == self.note.id)['opens'], 1)

    # ── ?from= / ?to= date range ──────────────────────────────────────────────

    def _open_days_ago(self, n):
        """One logged open on self.note, n days back. Returns its local date."""
        code = self.tracing.code_for(self.student.id, self.note.id)
        log = self.DownloadLog.objects.create(user=self.student, note=self.note, code=code)
        when = timezone.now() - timedelta(days=n)
        self.DownloadLog.objects.filter(pk=log.pk).update(created_at=when)
        return timezone.localtime(when).date().isoformat()

    def _opens(self, qs=''):
        resp = self._client(self.admin).get(f'/api/admin/note-views/{qs}')
        self.assertEqual(resp.status_code, 200)
        row = next((r for r in resp.data if r['id'] == self.note.id), None)
        return row['opens'] if row else 0

    def test_note_views_date_range_includes_both_end_days(self):
        d10 = self._open_days_ago(10)
        self._open_days_ago(5)
        self._open_days_ago(0)
        self.assertEqual(self._opens(), 3)                      # all time
        d5 = timezone.localtime(timezone.now() - timedelta(days=5)).date().isoformat()
        # Both boundary days count, so the 10-day-old and 5-day-old opens are in
        # and today's is out.
        self.assertEqual(self._opens(f'?from={d10}&to={d5}'), 2)

    def test_note_views_accepts_an_open_ended_range(self):
        self._open_days_ago(10)
        self._open_days_ago(0)
        d3 = timezone.localtime(timezone.now() - timedelta(days=3)).date().isoformat()
        self.assertEqual(self._opens(f'?to={d3}'), 1)           # everything up to d3
        self.assertEqual(self._opens(f'?from={d3}'), 1)         # everything from d3 on

    def test_note_views_tolerates_a_backwards_range(self):
        d10 = self._open_days_ago(10)
        self._open_days_ago(0)
        today = timezone.localtime().date().isoformat()
        # from later than to — swapped rather than returning nothing.
        self.assertEqual(self._opens(f'?from={today}&to={d10}'), 2)

    def test_note_views_ignores_unparseable_dates(self):
        self._open_days_ago(0)
        self.assertEqual(self._opens('?from=nonsense&to='), 1)   # falls back to all time
        self.assertEqual(self._opens('?from=2026-02-31'), 1)     # well-formed, not a real day

    def test_note_views_reports_purchases_and_leaves_free_blank(self):
        # A paid chapter reports how many students own it; a free one reports null
        # so the admin table leaves the cell blank.
        other = User.objects.create_user('buyer2@x.com', 'pw', name='B2')
        Access.objects.create(user=other, note=self.note)   # self.student already owns it
        free = Note.objects.create(course=self.course, chapter_number=7,
                                   chapter_title='Free intro', price=Decimal('0'))
        self.DownloadLog.objects.create(
            user=self.student, note=self.note,
            code=self.tracing.code_for(self.student.id, self.note.id))
        self.DownloadLog.objects.create(user=None, note=free, code='', ip='1.1.1.1')
        resp = self._client(self.admin).get('/api/admin/note-views/')
        paid_row = next(r for r in resp.data if r['id'] == self.note.id)
        free_row = next(r for r in resp.data if r['id'] == free.id)
        self.assertEqual(paid_row['purchases'], 2)   # student + other own it
        self.assertIsNone(free_row['purchases'])     # free chapters are never bought

    def test_note_views_reports_guests_apart_from_students(self):
        free = Note.objects.create(course=self.course, chapter_number=8,
                                   chapter_title='Basics', price=Decimal('0'))
        self.DownloadLog.objects.create(user=None, note=free, code='', ip='9.9.9.9')
        self.DownloadLog.objects.create(user=None, note=free, code='', ip='9.9.9.8')
        self.DownloadLog.objects.create(user=self.student, note=free,
                                        code=self.tracing.code_for(self.student.id, free.id))
        resp = self._client(self.admin).get('/api/admin/note-views/')
        row = next(r for r in resp.data if r['id'] == free.id)
        self.assertEqual(row['opens'], 3)          # 2 guests + 1 student
        self.assertEqual(row['students'], 1)       # unique accounts (guests excluded)
        self.assertEqual(row['guests'], 2)
        self.assertEqual(row['readers'], 3)


class AdminAlertTests(TestCase):
    """A student placing an order, uploading, or reviewing emails the admin."""

    def setUp(self):
        self.student = User.objects.create_user('sara@x.com', 'pw', name='Sara Ali')
        self.admin = User.objects.create_user('adm@x.com', 'pw', name='Adm', role='admin')
        self.course = Course.objects.create(name='ITIS103')
        self.note = Note.objects.create(course=self.course, chapter_number=1,
                                        chapter_title='Intro', price=Decimal('1.500'))

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    @patch('api.emails._send_async')
    def test_order_alerts_admin(self, mock_send):
        resp = self._client(self.student).post(
            '/api/orders/', {'note_ids': [self.note.id], 'code': 'AB12CD'}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(mock_send.called)
        payload = mock_send.call_args[0][0]
        self.assertEqual(payload['to'], ['support@notati.app'])
        self.assertIn('order', payload['subject'].lower())
        self.assertIn('sara@x.com', payload['html'])
        self.assertIn('Open Notati', payload['html'])          # button label
        self.assertIn('https://notati.app', payload['html'])   # button link

    @patch('api.emails._send_async')
    def test_upload_alerts_admin(self, mock_send):
        resp = self._client(self.student).post(
            '/api/uploads/', {'title': 'My lecture notes'}, format='json')
        self.assertIn(resp.status_code, (200, 201))
        self.assertTrue(mock_send.called)
        self.assertIn('upload', mock_send.call_args[0][0]['subject'].lower())

    @patch('api.emails._send_async')
    def test_review_alerts_admin(self, mock_send):
        resp = self._client(self.student).post(
            '/api/testimonials/submit/', {'text': 'Great, clear notes!'}, format='json')
        self.assertIn(resp.status_code, (200, 201))
        self.assertTrue(mock_send.called)
        self.assertIn('review', mock_send.call_args[0][0]['subject'].lower())

    @patch('api.emails._send_async')
    def test_admin_own_actions_do_not_alert(self, mock_send):
        # Admin leaving a review should not email the admin (no self-notification).
        self._client(self.admin).post(
            '/api/testimonials/submit/', {'text': 'internal'}, format='json')
        self.assertFalse(mock_send.called)


class IdorTests(TestCase):
    """IDs are sequential integers (BigAutoField), so they're trivially guessable.
    That's only safe because the server authorises every object access instead of
    trusting the ID. Here 'Mallory' plays the attacker: she guesses 'Alice's'
    resource IDs from the URL and must be refused on every one. The positive-control
    tests at the end prove the refusals are *targeted* — Alice and the admin still
    get through — so a passing suite can't just be a blanket 403/404 on everything."""

    def setUp(self):
        self.alice = User.objects.create_user('alice@x.com', 'pw', name='Alice')
        self.mallory = User.objects.create_user('mallory@x.com', 'pw', name='Mallory')
        self.admin = User.objects.create_user('adm@x.com', 'pw', name='Adm', role='admin')

        self.course = Course.objects.create(name='ITIS103')
        # A paid note Mallory has NOT bought.
        self.paid = Note.objects.create(course=self.course, chapter_number=1,
                                        chapter_title='Paid', price=Decimal('2.000'))
        self.paid_file = NoteFile.objects.create(
            note=self.paid, file=SimpleUploadedFile('p.pdf', b'%PDF-1.4 x'))

        # Everything below belongs to Alice. Mallory owns none of it.
        self.alice_upload = Upload.objects.create(
            user=self.alice, title="Alice's notes",
            file=SimpleUploadedFile('a.pdf', b'%PDF-1.4 x'))
        self.alice_file = UploadFile.objects.create(
            upload=self.alice_upload, file=SimpleUploadedFile('af.pdf', b'%PDF-1.4 x'))
        self.alice_order = Order.objects.create(user=self.alice, status='pending')

    def _c(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _rows(self, resp):
        return resp.data['results'] if isinstance(resp.data, dict) else resp.data

    # ── Uploads: queryset is scoped to the owner, so a guessed ID looks absent (404) ──

    def test_cannot_read_another_students_upload(self):
        resp = self._c(self.mallory).get(f'/api/uploads/{self.alice_upload.id}/')
        self.assertEqual(resp.status_code, 404)

    def test_cannot_modify_another_students_upload(self):
        resp = self._c(self.mallory).patch(
            f'/api/uploads/{self.alice_upload.id}/', {'title': 'hacked'}, format='json')
        self.assertEqual(resp.status_code, 404)
        self.alice_upload.refresh_from_db()
        self.assertEqual(self.alice_upload.title, "Alice's notes")   # untouched

    def test_cannot_delete_another_students_upload(self):
        resp = self._c(self.mallory).delete(f'/api/uploads/{self.alice_upload.id}/')
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(Upload.objects.filter(id=self.alice_upload.id).exists())

    # ── Downloads: explicit ownership check returns 403 before any file is served ──

    def test_cannot_download_another_students_upload(self):
        resp = self._c(self.mallory).get(f'/api/uploads/{self.alice_upload.id}/download/')
        self.assertEqual(resp.status_code, 403)

    def test_cannot_download_another_students_upload_file(self):
        resp = self._c(self.mallory).get(f'/api/upload-files/{self.alice_file.id}/download/')
        self.assertEqual(resp.status_code, 403)

    def test_cannot_read_another_students_upload_file_metadata(self):
        resp = self._c(self.mallory).get(f'/api/upload-files/{self.alice_file.id}/')
        self.assertEqual(resp.status_code, 404)

    # ── Paid notes: no Access grant → 403; not logged in → 401 ──

    def test_cannot_download_paid_note_without_access(self):
        resp = self._c(self.mallory).get(f'/api/notes/{self.paid.id}/download/')
        self.assertEqual(resp.status_code, 403)

    def test_cannot_download_paid_note_file_without_access(self):
        resp = self._c(self.mallory).get(f'/api/note-files/{self.paid_file.id}/download/')
        self.assertEqual(resp.status_code, 403)

    def test_guest_cannot_download_paid_note(self):
        resp = APIClient().get(f'/api/notes/{self.paid.id}/download/')
        self.assertEqual(resp.status_code, 401)

    # ── Orders: a student only ever sees their own list, and can't change status ──

    def test_order_list_is_scoped_to_owner(self):
        resp = self._c(self.mallory).get('/api/orders/')
        self.assertEqual(resp.status_code, 200)
        ids = [o['id'] for o in self._rows(resp)]
        self.assertNotIn(self.alice_order.id, ids)   # Alice's order is invisible to Mallory

    def test_student_cannot_change_order_status(self):
        # The only order-detail route is admin-only, so a student PATCH is refused
        # and the order is left untouched.
        resp = self._c(self.mallory).patch(
            f'/api/admin/orders/{self.alice_order.id}/', {'status': 'paid'}, format='json')
        self.assertEqual(resp.status_code, 403)
        self.alice_order.refresh_from_db()
        self.assertEqual(self.alice_order.status, 'pending')

    # ── Admin-only endpoint the screenshot came from: user records ──

    def test_student_cannot_read_admin_user_detail(self):
        resp = self._c(self.mallory).get(f'/api/admin/users/{self.alice.id}/')
        self.assertEqual(resp.status_code, 403)

    # ── Positive controls: the refusals above are authorisation, not broken routes ──

    def test_owner_can_read_her_own_upload(self):
        resp = self._c(self.alice).get(f'/api/uploads/{self.alice_upload.id}/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['title'], "Alice's notes")

    def test_admin_can_read_any_upload(self):
        resp = self._c(self.admin).get(f'/api/uploads/{self.alice_upload.id}/')
        self.assertEqual(resp.status_code, 200)

    def test_ids_really_are_sequential(self):
        # Proves the premise of the whole class: consecutive rows get consecutive IDs,
        # so an attacker can guess a neighbour's ID by ±1. Safety comes from the
        # authorisation checks above, not from the IDs being unguessable.
        u1 = Upload.objects.create(user=self.alice, title='one')
        u2 = Upload.objects.create(user=self.mallory, title='two')
        self.assertEqual(u2.id, u1.id + 1)


class EmailNormalizationTests(TestCase):
    """One email address = one account, regardless of letter case. Emails are
    stored lowercased so 'Fatima@…' and 'fatima@…' can't both sign up."""

    def setUp(self):
        cache.clear()  # reset register throttle counters

    def _register(self, email):
        with patch('api.views.emails.send_code_email'):
            return APIClient().post('/api/auth/register/', {
                'name': 'X', 'email': email, 'password': 'Tr0ub4dour!', 'phone': '33112233',
            }, format='json')

    def test_email_is_stored_lowercased(self):
        resp = self._register('Fatima@Gmail.com')
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(User.objects.filter(email='fatima@gmail.com').exists())
        self.assertFalse(User.objects.filter(email='Fatima@Gmail.com').exists())

    def test_case_variant_of_existing_account_is_rejected(self):
        User.objects.create_user('fatima@gmail.com', 'pw', name='Fatima')  # active
        resp = self._register('FATIMA@gmail.com')
        self.assertEqual(resp.status_code, 400)
        # Still exactly one account for that address.
        self.assertEqual(User.objects.filter(email__iexact='fatima@gmail.com').count(), 1)


class LoginLockoutTests(TestCase):
    """Four consecutive wrong passwords lock the account for an hour. A correct
    password or a password reset clears the streak."""

    def setUp(self):
        cache.clear()  # reset per-IP login throttle counters
        self.pw = 'Correct-Horse-9'
        self.user = User.objects.create_user('lock@x.com', self.pw, name='Locky')

    def _login(self, password):
        return APIClient().post(
            '/api/auth/login/', {'email': 'lock@x.com', 'password': password}, format='json')

    def test_four_wrong_attempts_lock_the_account(self):
        for _ in range(3):
            self.assertEqual(self._login('nope').status_code, 401)   # invalid creds
        fourth = self._login('nope')                                 # trips the lock
        self.assertEqual(fourth.status_code, 429)
        self.assertIn('locked', fourth.data['detail'].lower())
        # The correct password is refused while the lock is active.
        self.assertEqual(self._login(self.pw).status_code, 429)

    def test_success_resets_the_streak(self):
        self.assertEqual(self._login('nope').status_code, 401)
        self.assertEqual(self._login('nope').status_code, 401)
        self.assertEqual(self._login(self.pw).status_code, 200)      # correct → resets
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_login_attempts, 0)
        self.assertIsNone(self.user.login_locked_until)

    def test_password_reset_lifts_the_lock(self):
        for _ in range(4):
            self._login('nope')                                      # lock it
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.login_locked_until)
        captured = {}
        with patch('api.views.emails.send_code_email',
                   side_effect=lambda u, code, purpose: captured.update(code=code)):
            APIClient().post('/api/auth/password/forgot/', {'email': 'lock@x.com'}, format='json')
        resp = APIClient().post('/api/auth/password/reset/', {
            'email': 'lock@x.com', 'code': captured['code'], 'new_password': 'Br4ndNew!!',
        }, format='json')
        self.assertEqual(resp.status_code, 200)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.login_locked_until)
        self.assertEqual(self.user.failed_login_attempts, 0)

    def test_unknown_email_never_locks_and_does_not_error(self):
        resp = APIClient().post(
            '/api/auth/login/', {'email': 'ghost@x.com', 'password': 'x'}, format='json')
        self.assertEqual(resp.status_code, 401)   # ordinary invalid credentials, no crash


class OrderPaidEmailTests(TestCase):
    """When the admin marks an order paid (granting access), the student gets a
    'chapters unlocked' email with the chapter list and a button to the library."""

    def setUp(self):
        cache.clear()
        self.course = Course.objects.create(name='MGMT233', college='Business')
        self.n1 = Note.objects.create(course=self.course, chapter_number=4,
                                      chapter_title='Working Capital', price=Decimal('2.000'))
        self.student = User.objects.create_user('buyer@x.com', 'pw', name='Sara Ali')
        self.admin = User.objects.create_user('adm@x.com', 'pw', name='Adm', role='admin')

    def _c(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _place_order(self):
        return self._c(self.student).post(
            '/api/orders/', {'note_ids': [self.n1.id]}, format='json').data['id']

    @patch('api.emails._send_async')
    def test_marking_paid_emails_the_customer(self, mock_send):
        oid = self._place_order()
        mock_send.reset_mock()   # ignore the admin-alert email from order placement
        resp = self._c(self.admin).patch(
            f'/api/admin/orders/{oid}/', {'status': 'paid'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mock_send.called)
        payload = mock_send.call_args[0][0]
        self.assertEqual(payload['to'], ['buyer@x.com'])
        self.assertIn('unlock', payload['subject'].lower())
        self.assertIn('Working Capital', payload['html'])       # the chapter they bought
        self.assertIn('https://notati.app', payload['html'])    # button link to the library

    @patch('api.emails._send_async')
    def test_paid_order_is_not_re_emailed(self, mock_send):
        oid = self._place_order()
        self._c(self.admin).patch(f'/api/admin/orders/{oid}/', {'status': 'paid'}, format='json')
        mock_send.reset_mock()
        # Saving an already-paid order again must not re-send the unlock email.
        self._c(self.admin).patch(f'/api/admin/orders/{oid}/', {'status': 'paid'}, format='json')
        self.assertFalse(mock_send.called)

    @patch('api.emails._send_async')
    def test_cancelling_does_not_email(self, mock_send):
        oid = self._place_order()
        mock_send.reset_mock()
        self._c(self.admin).patch(
            f'/api/admin/orders/{oid}/', {'status': 'cancelled'}, format='json')
        self.assertFalse(mock_send.called)


class ChapterUpdateNotifyTests(TestCase):
    """Admin can email this semester's owners of a chapter that it was updated.
    Only owners, only this term's, only admins can trigger it, and no owners
    means no emails."""

    def setUp(self):
        Semester.objects.all().delete()
        self.last = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                            is_summer=True)
        self.now = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.course = Course.objects.create(name='ITNE233', college='IT')
        self.note = Note.objects.create(course=self.course, chapter_number=2,
                                        chapter_title='Application layer', price=Decimal('2.000'))
        self.owner1 = User.objects.create_user('o1@x.com', 'pw', name='Owner One')
        self.owner2 = User.objects.create_user('o2@x.com', 'pw', name='Owner Two')
        self.nonowner = User.objects.create_user('none@x.com', 'pw', name='No Access')
        self.admin = User.objects.create_user('adm@x.com', 'pw', name='Adm', role='admin')
        Access.objects.create(user=self.owner1, note=self.note, semester=self.now)
        Access.objects.create(user=self.owner2, note=self.note, semester=self.now)

    def _c(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    @patch('api.emails._send_async')
    def test_notify_emails_only_owners(self, mock_send):
        resp = self._c(self.admin).post(f'/api/notes/{self.note.id}/notify-update/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['count'], 2)
        recipients = sorted(call.args[0]['to'][0] for call in mock_send.call_args_list)
        self.assertEqual(recipients, ['o1@x.com', 'o2@x.com'])   # non-owner excluded
        html = mock_send.call_args_list[0].args[0]['html']
        self.assertIn('Application layer', html)                 # names the chapter
        self.assertIn('https://notati.app', html)                # button to the library

    @patch('api.emails._send_async')
    def test_notify_with_no_owners_sends_nothing(self, mock_send):
        orphan = Note.objects.create(course=self.course, chapter_number=9,
                                     chapter_title='Intro', price=Decimal('0'))
        resp = self._c(self.admin).post(f'/api/notes/{orphan.id}/notify-update/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['count'], 0)
        self.assertFalse(mock_send.called)

    def test_students_cannot_trigger_notify(self):
        resp = self._c(self.owner1).post(f'/api/notes/{self.note.id}/notify-update/')
        self.assertEqual(resp.status_code, 403)

    @patch('api.emails._send_async')
    def test_last_terms_owners_are_left_alone(self, mock_send):
        old_owner = User.objects.create_user('old@x.com', 'pw', name='Old')
        Access.objects.create(user=old_owner, note=self.note, semester=self.last)
        # A grant from before semesters were recorded at all is old by definition.
        legacy = User.objects.create_user('legacy@x.com', 'pw', name='Legacy')
        Access.objects.create(user=legacy, note=self.note, semester=None)

        resp = self._c(self.admin).post(f'/api/notes/{self.note.id}/notify-update/')
        self.assertEqual(resp.data['count'], 2)
        self.assertEqual(resp.data['semester'], 'Semester 11')
        recipients = sorted(call.args[0]['to'][0] for call in mock_send.call_args_list)
        self.assertEqual(recipients, ['o1@x.com', 'o2@x.com'])

    @patch('api.emails._send_async')
    def test_a_student_who_bought_it_again_this_term_is_mailed_once(self, mock_send):
        # Same student, two terms: still one person, one email.
        Access.objects.filter(user=self.owner1).update(semester=self.last)
        other = Note.objects.create(course=self.course, chapter_number=3,
                                    chapter_title='Transport', price=Decimal('2.000'))
        Access.objects.create(user=self.owner1, note=other, semester=self.now)
        resp = self._c(self.admin).post(f'/api/notes/{self.note.id}/notify-update/')
        self.assertEqual(resp.data['count'], 1)      # owner2 only; owner1 is last term here
        self.assertEqual(mock_send.call_args_list[0].args[0]['to'], ['o2@x.com'])

    def test_the_admin_can_see_the_count_before_sending(self):
        resp = self._c(self.admin).get(f'/api/notes/{self.note.id}/notify-update/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual((resp.data['count'], resp.data['semester']), (2, 'Semester 11'))

    def test_the_admin_advancing_a_semester_changes_who_is_mailed(self):
        self.assertEqual(self._c(self.admin)
                         .get(f'/api/notes/{self.note.id}/notify-update/').data['count'], 2)
        Semester.objects.create(label='Semester 12', position=12).make_current()
        self.assertEqual(self._c(self.admin)
                         .get(f'/api/notes/{self.note.id}/notify-update/').data['count'], 0)


class SemesterTests(TestCase):
    """The term a sale is filed under — a label the admin controls, with an
    optional start date as a safety net against forgetting to switch it."""

    def setUp(self):
        Semester.objects.all().delete()
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='S')
        self.course  = Course.objects.create(name='ITNE233', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=1,
                                           chapter_title='Intro', price=Decimal('1.500'))
        self.s10 = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                           is_summer=True, is_current=True)
        self.s11 = Semester.objects.create(label='Semester 11', position=11)

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def test_current_is_the_flagged_one(self):
        self.assertEqual(Semester.current(), self.s10)

    def test_start_date_advances_the_current_semester_on_its_own(self):
        # Forgetting to flip the switch must not misfile sales: a start date that
        # has passed takes over by itself.
        self.s11.starts_on = timezone.localdate() - timedelta(days=1)
        self.s11.save()
        self.assertEqual(Semester.current(), self.s11)
        self.s10.refresh_from_db(); self.s11.refresh_from_db()
        self.assertFalse(self.s10.is_current)
        self.assertTrue(self.s11.is_current)

    def test_a_future_start_date_does_not_advance_yet(self):
        self.s11.starts_on = timezone.localdate() + timedelta(days=2)
        self.s11.save()
        self.assertEqual(Semester.current(), self.s10)

    def test_new_orders_are_stamped_with_the_current_semester(self):
        BagItem.objects.create(user=self.student, note=self.note)
        resp = self._client(self.student).post('/api/orders/')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Order.objects.get(pk=resp.data['id']).semester, self.s10)

    def test_marking_an_old_order_paid_keeps_its_own_semester(self):
        # A sale belongs to the term it was made in, not the term you happened to
        # confirm the payment in.
        order = Order.objects.create(user=self.student, status='pending', semester=self.s10)
        OrderItem.objects.create(order=order, note=self.note, course_name='ITNE233',
                                 chapter_number='1', chapter_title='Intro',
                                 price=Decimal('1.500'))
        self.s11.make_current()
        self._client(self.admin).patch(f'/api/admin/orders/{order.id}/', {'status': 'paid'})
        self.assertEqual(Access.objects.get(user=self.student, note=self.note).semester,
                         self.s10)

    def test_make_current_clears_the_previous_one(self):
        self.s11.make_current()
        self.s10.refresh_from_db()
        self.assertFalse(self.s10.is_current)
        self.assertEqual(Semester.objects.filter(is_current=True).count(), 1)

    def test_semester_list_is_admin_only(self):
        self.assertEqual(self._client(self.student).get('/api/admin/semesters/').status_code, 403)
        resp = self._client(self.admin).get('/api/admin/semesters/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['current']['label'], 'Semester 10 (Summer)')

    def test_switching_semester_through_the_api(self):
        resp = self._client(self.admin).patch(f'/api/admin/semesters/{self.s11.id}/',
                                              {'is_current': True})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Semester.current(), self.s11)

    def test_a_semester_with_sales_cannot_be_deleted(self):
        Order.objects.create(user=self.student, status='paid', semester=self.s10)
        resp = self._client(self.admin).delete(f'/api/admin/semesters/{self.s10.id}/')
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(Semester.objects.filter(pk=self.s10.pk).exists())


class SalesWorkbookTests(TestCase):
    """The workbook keeps the two tables the record has always been kept in:
    a Courses grid and a semsters grid, with the hand-kept years merged into
    the same cells as the website's own counts."""

    def setUp(self):
        Semester.objects.all().delete()
        self.s9  = Semester.objects.create(label='Semester 9', position=9)
        self.s10 = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                           is_summer=True, is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara', college='IT')

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _sell(self, course_name, semester=None, price='2.000', discount=0, when=None):
        course = Course.objects.get_or_create(name=course_name, defaults={'college': 'IT'})[0]
        chapter = course.notes.count() + 1
        note = Note.objects.create(course=course, chapter_number=chapter,
                                   chapter_title='Ch', price=Decimal(price))
        order = Order.objects.create(user=self.student, status='paid',
                                     semester=semester or self.s10,
                                     discount_percent=discount,
                                     discount_code='SAVE' if discount else '',
                                     paid_at=when or timezone.now())
        OrderItem.objects.create(order=order, note=note, course_name=course_name,
                                 chapter_number=str(chapter), chapter_title='Ch',
                                 price=Decimal(price))
        # Confirming an order is what grants access, and the grant is what the
        # record counts — so a realistic paid order always has one, stamped at
        # the moment the payment was confirmed.
        net = Decimal(price) * (100 - discount) / 100
        grant, made = Access.objects.get_or_create(
            user=order.user, note=note,
            defaults={'semester': order.semester, 'price': net})
        if made and when:
            Access.objects.filter(pk=grant.pk).update(granted_at=when)
        return order

    def _wb(self):
        from . import workbook
        import openpyxl
        _, blob = workbook.build_sales_workbook()
        return openpyxl.load_workbook(BytesIO(blob))

    def _row(self, ws, label):
        for row in ws.iter_rows():
            if row[0].value == label:
                return [c.value for c in row]
        raise AssertionError(f'no row {label!r} in {ws.title!r}')

    def _headers(self, ws):
        return [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]

    def _calc(self, ws, row_label, col):
        """Resolve a =SUM(range) total cell by adding up the cells it points at.

        This checks the range is right — an off-by-one there is the whole risk
        of writing formulas instead of answers, and openpyxl hands back the
        formula text rather than a computed value."""
        import openpyxl.utils
        value = self._row(ws, row_label)[col]
        self.assertTrue(isinstance(value, str) and value.startswith('=SUM('),
                        f'{row_label!r} col {col} is not a SUM formula: {value!r}')
        ref = value[len('=SUM('):].rstrip(')')
        total = 0
        for line in ws[ref]:
            for cell in (line if isinstance(line, tuple) else (line,)):
                if isinstance(cell.value, (int, float)):
                    total += cell.value
        return round(total, 3)

    # ── shape ──
    def test_only_the_three_sheets(self):
        self.assertEqual(self._wb().sheetnames, ['semsters', 'Courses', 'Sales ledger'])

    def test_courses_sheet_matches_the_old_layout(self):
        ws = self._wb()['Courses']
        heads = self._headers(ws)
        self.assertEqual(heads[0], 'Semester')
        self.assertEqual(heads[-1], 'Number Of Copies')
        self.assertIn('ITIS103', heads)                 # from the old record
        labels = [r[0].value for r in ws.iter_rows()]
        self.assertIn('Total copies sold', labels)
        self.assertIn('Total value of copies sold', labels)

    def test_semsters_sheet_matches_the_old_layout(self):
        ws = self._wb()['semsters']
        heads = self._headers(ws)
        self.assertEqual(heads[0], 'Month')
        self.assertIn('Semester 1', heads)
        labels = [r[0].value for r in ws.iter_rows()]
        self.assertEqual(labels[1:7], [f'Month {n}' for n in range(1, 7)])
        self.assertIn('Total', labels)
        self.assertIn('Per month', labels)

    # ── merging ──
    def test_old_and_new_copies_land_in_the_same_column(self):
        # The old record has 472 ITIS103 copies; two more sell through the site.
        self._sell('ITIS103'); self._sell('ITIS103')
        ws = self._wb()['Courses']
        col = self._headers(ws).index('ITIS103')
        self.assertEqual(self._calc(ws, 'Total copies sold', col), 474)

    def test_a_renamed_course_keeps_one_column(self):
        self._sell('ACC112 / ACA112')                   # was plain ACC112 back then
        ws = self._wb()['Courses']
        heads = [h for h in self._headers(ws) if h and h.upper().startswith('ACC112')]
        self.assertEqual(heads, ['ACC112 / ACA112'])
        col = self._headers(ws).index('ACC112 / ACA112')
        self.assertEqual(self._calc(ws, 'Total copies sold', col), 301)   # 300 + 1

    def test_old_semester_rows_survive_untouched(self):
        ws = self._wb()['Courses']
        col = self._headers(ws).index('ITIS103')
        self.assertEqual(self._row(ws, 'Semester 1')[col], 46)

    def test_no_pay_stays_text_not_zero(self):
        ws = self._wb()['Courses']
        self.assertIn('No Pay', self._row(ws, 'Semester 1'))

    def test_a_website_sale_shows_in_its_semester_row(self):
        self._sell('ITIS103', semester=self.s10)
        ws = self._wb()['Courses']
        col = self._headers(ws).index('ITIS103')
        self.assertEqual(self._row(ws, 'Semester 10 (Summer)')[col], 1)

    def test_value_row_adds_old_value_and_new_revenue(self):
        self._sell('ITIS103', price='2.000')
        wb = self._wb(); ws = wb['Courses']
        col = self._headers(ws).index('ITIS103')
        self.assertAlmostEqual(_value_of(wb, self._row(ws, 'Total value of copies sold')[col]),
                               560.5 + 2.0, places=3)   # old 560.5 + this sale

    def test_discount_comes_off_the_value(self):
        self._sell('ITIS103', price='2.000', discount=25)
        wb = self._wb(); ws = wb['Courses']
        col = self._headers(ws).index('ITIS103')
        self.assertAlmostEqual(_value_of(wb, self._row(ws, 'Total value of copies sold')[col]),
                               560.5 + 1.5, places=3)

    # ── semsters ──
    def test_website_revenue_is_numbered_by_month_within_the_semester(self):
        now = timezone.now()
        self._sell('ITIS103', semester=self.s10, price='2.000', when=now - timedelta(days=70))
        self._sell('ITIS103', semester=self.s10, price='3.000', when=now)
        ws = self._wb()['semsters']
        col = self._headers(ws).index('Semester 10 (Summer)')
        self.assertEqual(self._row(ws, 'Month 1')[col], 2.0)    # first selling month
        self.assertEqual(self._calc(ws, 'Total', col), 5.0)

    def test_old_monthly_revenue_is_preserved(self):
        ws = self._wb()['semsters']
        col = self._headers(ws).index('Semester 2')
        self.assertEqual(self._row(ws, 'Month 1')[col], 274.0)
        self.assertEqual(self._calc(ws, 'Total', col), 780.0)

    def test_old_and_new_revenue_add_up_in_the_same_semester(self):
        self._sell('ITIS103', semester=self.s9, price='2.000')
        ws = self._wb()['semsters']
        col = self._headers(ws).index('Semester 9')
        self.assertEqual(self._calc(ws, 'Total', col), 709.5 + 2.0)

    # ── ledger + endpoint ──
    def test_ledger_carries_the_detail(self):
        self._sell('ITIS103')
        ws = self._wb()['Sales ledger']
        flat = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('Sara', flat)
        self.assertIn('Semester 10 (Summer)', flat)

    def test_pending_and_cancelled_are_never_counted(self):
        Order.objects.create(user=self.student, status='pending', semester=self.s10)
        Order.objects.create(user=self.student, status='cancelled', semester=self.s10)
        ws = self._wb()['Courses']
        self.assertEqual(self._calc(ws, 'Semester 10 (Summer)', -1), 0)

    def test_endpoint_returns_a_spreadsheet_to_the_admin(self):
        self._sell('ITIS103')
        resp = self._client(self.admin).get('/api/admin/sales-workbook/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheetml', resp['Content-Type'])
        self.assertTrue(resp.content.startswith(b'PK'))

    def test_students_cannot_download_the_sales_workbook(self):
        resp = self._client(self.student).get('/api/admin/sales-workbook/')
        self.assertEqual(resp.status_code, 403)

    def test_builds_cleanly_with_no_sales_at_all(self):
        wb = self._wb()
        self.assertEqual(self._calc(wb['Courses'], 'Total copies sold', -1), 4452)


class WorkbookStaysCurrentTests(TestCase):
    """End-to-end: a student buys, the admin marks it paid, the admin downloads
    the workbook — and the new numbers are in it. Everything goes through the
    real HTTP endpoints, so this proves the whole chain, not just the builder."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                               is_summer=True, is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara', college='IT')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Layers', price=Decimal('2.000'))

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _download(self):
        """Download the workbook exactly as the admin does, and read it back."""
        import openpyxl
        resp = self._client(self.admin).get('/api/admin/sales-workbook/')
        self.assertEqual(resp.status_code, 200)
        return openpyxl.load_workbook(BytesIO(resp.content))

    def _headers(self, ws):
        return [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]

    def _cell(self, ws, row_label, column_label):
        col = self._headers(ws).index(column_label)
        for row in ws.iter_rows():
            if row[0].value == row_label:
                return row[col].value
        raise AssertionError(f'no row {row_label!r}')

    def _buy(self, note):
        """The student places a real order through the API."""
        resp = self._client(self.student).post('/api/orders/', {'note_ids': [note.id]},
                                               format='json')
        self.assertEqual(resp.status_code, 201)
        return resp.data['id']

    def _mark_paid(self, order_id):
        resp = self._client(self.admin).patch(f'/api/admin/orders/{order_id}/',
                                              {'status': 'paid'}, format='json')
        self.assertEqual(resp.status_code, 200)

    # ── a sale reaching the file ──
    def test_a_paid_sale_shows_up_in_the_next_download(self):
        before = self._cell(self._download()['Courses'], 'Semester 10 (Summer)', 'ITIS103')
        self.assertIsNone(before)                       # nothing sold yet

        self._mark_paid(self._buy(self.note))

        after = self._cell(self._download()['Courses'], 'Semester 10 (Summer)', 'ITIS103')
        self.assertEqual(after, 1)

    def test_a_pending_order_is_invisible_until_it_is_marked_paid(self):
        order_id = self._buy(self.note)
        # Buying alone is not revenue — the admin confirms payment by hand.
        self.assertIsNone(
            self._cell(self._download()['Courses'], 'Semester 10 (Summer)', 'ITIS103'))
        self._mark_paid(order_id)
        self.assertEqual(
            self._cell(self._download()['Courses'], 'Semester 10 (Summer)', 'ITIS103'), 1)

    def test_each_further_sale_moves_the_number(self):
        for expected in (1, 2, 3):
            note = Note.objects.create(course=self.course, chapter_number=10 + expected,
                                       chapter_title='Ch', price=Decimal('1.000'))
            self._mark_paid(self._buy(note))
            self.assertEqual(
                self._cell(self._download()['Courses'], 'Semester 10 (Summer)', 'ITIS103'),
                expected)

    def test_revenue_reaches_the_semsters_sheet(self):
        self._mark_paid(self._buy(self.note))
        ws = self._download()['semsters']
        self.assertEqual(self._cell(ws, 'Month 1', 'Semester 10 (Summer)'), 2.0)

    # ── a new course appearing ──
    def test_adding_a_course_puts_it_in_the_file_before_it_has_sold(self):
        new = Course.objects.create(name='ITCY999', college='IT')
        Note.objects.create(course=new, chapter_number=1, chapter_title='New',
                            price=Decimal('1.000'))
        # No sale yet — the column is still there, just empty.
        self.assertIn('ITCY999', self._headers(self._download()['Courses']))

    def test_an_empty_course_shell_gets_no_column(self):
        # A course with no chapters is a typo or a leftover, not something on
        # sale — it stays out of the file until it has content.
        Course.objects.create(name='ITIS10333', college='IT')
        self.assertNotIn('ITIS10333', self._headers(self._download()['Courses']))

    def test_a_brand_new_course_fills_in_once_it_sells(self):
        new = Course.objects.create(name='ITCY999', college='IT')
        note = Note.objects.create(course=new, chapter_number=1, chapter_title='New',
                                   price=Decimal('3.000'))
        self._mark_paid(self._buy(note))

        wb = self._download(); ws = wb['Courses']
        self.assertEqual(self._cell(ws, 'Semester 10 (Summer)', 'ITCY999'), 1)
        self.assertEqual(_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITCY999')), 3.0)

    def test_a_deleted_course_keeps_its_column_for_past_sales(self):
        new = Course.objects.create(name='ITOLD100', college='IT')
        note = Note.objects.create(course=new, chapter_number=1, chapter_title='Old',
                                   price=Decimal('1.000'))
        self._mark_paid(self._buy(note))
        new.delete()                                    # course retired afterwards
        ws = self._download()['Courses']
        self.assertIn('ITOLD100', self._headers(ws))    # the sale keeps its column
        self.assertEqual(self._cell(ws, 'Semester 10 (Summer)', 'ITOLD100'), 1)

    def test_a_new_course_is_added_after_the_ones_the_old_record_had(self):
        new = Course.objects.create(name='ZZZ100', college='IT')
        Note.objects.create(course=new, chapter_number=1, chapter_title='N',
                            price=Decimal('1.000'))
        heads = [h for h in self._headers(self._download()['Courses']) if h]
        self.assertLess(heads.index('ITIS103'), heads.index('ZZZ100'))

    # ── a new semester appearing ──
    def test_a_new_semester_becomes_a_row_and_a_column(self):
        resp = self._client(self.admin).post('/api/admin/semesters/',
                                             {'label': 'Semester 11'}, format='json')
        self.assertEqual(resp.status_code, 201)
        self._client(self.admin).patch(f'/api/admin/semesters/{resp.data["id"]}/',
                                       {'is_current': True}, format='json')
        self._mark_paid(self._buy(self.note))

        wb = self._download()
        self.assertEqual(self._cell(wb['Courses'], 'Semester 11', 'ITIS103'), 1)
        self.assertIn('Semester 11', self._headers(wb['semsters']))
        self.assertEqual(self._cell(wb['semsters'], 'Month 1', 'Semester 11'), 2.0)

    # ── history is never rewritten ──
    def test_changing_a_price_later_does_not_rewrite_past_sales(self):
        self._mark_paid(self._buy(self.note))
        self.note.price = Decimal('9.000')              # put the price up afterwards
        self.note.save()
        wb = self._download(); ws = wb['Courses']
        self.assertEqual(_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITIS103')),
                         560.5 + 2.0)                   # still what was actually paid

    def test_the_hand_kept_years_never_move(self):
        self._mark_paid(self._buy(self.note))
        ws = self._download()['Courses']
        self.assertEqual(self._cell(ws, 'Semester 1', 'ITIS103'), 46)
        self.assertEqual(self._cell(ws, 'Semester 8', 'ITIS103'), 129)


class ManualUnlockCountsTests(TestCase):
    """A chapter unlocked by hand is a copy in a student's possession, and the
    Insights Sales page has always counted it. The workbook must agree."""

    def setUp(self):
        Semester.objects.all().delete()
        self.s10 = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                           is_summer=True)
        self.s11 = Semester.objects.create(label='Semester 11', position=11,
                                           is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara', college='IT')
        self.course  = Course.objects.create(name='ITNE233', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=3,
                                           chapter_title='Transport', price=Decimal('2.000'))
        self.free    = Note.objects.create(course=self.course, chapter_number=1,
                                           chapter_title='Intro', price=Decimal('0'))

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _wb(self):
        import openpyxl
        resp = self._client(self.admin).get('/api/admin/sales-workbook/')
        self.assertEqual(resp.status_code, 200)
        return openpyxl.load_workbook(BytesIO(resp.content))

    def _cell(self, ws, row_label, column_label):
        col = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))].index(column_label)
        for row in ws.iter_rows():
            if row[0].value == row_label:
                return row[col].value
        raise AssertionError(f'no row {row_label!r}')

    def _history_value(self, course):
        """What the hand-kept record already holds for a course. The value row
        merges old and new, so a test about a new sale has to start from it."""
        import json, pathlib
        from api.workbook import _course_key
        path = pathlib.Path(__file__).resolve().parent / 'sales_history.json'
        values = json.loads(path.read_text())['course_total_value']
        return next((v for k, v in values.items()
                     if _course_key(k) == _course_key(course)), 0) or 0

    def _unlock(self, note, user=None):
        """Unlock a chapter by hand, exactly as the Unlock access page does."""
        resp = self._client(self.admin).post(
            '/api/access/', {'user': (user or self.student).id, 'note': note.id},
            format='json')
        self.assertEqual(resp.status_code, 201)

    # ── the bug that was reported ──
    def test_a_hand_unlock_reaches_the_workbook(self):
        self.assertIsNone(self._cell(self._wb()['Courses'], 'Semester 11', 'ITNE233'))
        self._unlock(self.note)
        self.assertEqual(self._cell(self._wb()['Courses'], 'Semester 11', 'ITNE233'), 1)

    def test_a_hand_unlock_is_valued_at_list_price(self):
        self._unlock(self.note)
        wb = self._wb(); ws = wb['Courses']
        self.assertAlmostEqual(_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITNE233')),
                               self._history_value('ITNE233') + 2.0, places=3)

    def test_a_hand_unlock_lands_in_the_current_semester(self):
        self._unlock(self.note)
        ws = self._wb()['Courses']
        self.assertEqual(self._cell(ws, 'Semester 11', 'ITNE233'), 1)
        self.assertIsNone(self._cell(ws, 'Semester 10 (Summer)', 'ITNE233'))

    def test_a_hand_unlock_reaches_the_semsters_revenue_grid(self):
        self._unlock(self.note)
        self.assertEqual(self._cell(self._wb()['semsters'], 'Month 1', 'Semester 11'), 2.0)

    def test_the_ledger_says_how_the_chapter_was_obtained(self):
        self._unlock(self.note)
        flat = [c.value for row in self._wb()['Sales ledger'].iter_rows() for c in row]
        self.assertIn('Unlocked by hand', flat)
        self.assertIn('Sara', flat)

    def test_unlocking_a_free_chapter_is_not_a_sale(self):
        self._unlock(self.free)
        self.assertIsNone(self._cell(self._wb()['Courses'], 'Semester 11', 'ITNE233'))

    def test_a_paid_sale_is_not_double_counted_by_its_access_row(self):
        # Confirming an order also creates an Access row. The chapter must be
        # counted once, at what was paid, not twice.
        order = Order.objects.create(user=self.student, status='pending', semester=self.s11)
        OrderItem.objects.create(order=order, note=self.note, course_name='ITNE233',
                                 chapter_number='3', chapter_title='Transport',
                                 price=Decimal('2.000'))
        self._client(self.admin).patch(f'/api/admin/orders/{order.id}/',
                                       {'status': 'paid'}, format='json')
        wb = self._wb(); ws = wb['Courses']
        self.assertEqual(self._cell(ws, 'Semester 11', 'ITNE233'), 1)
        self.assertAlmostEqual(_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITNE233')),
                               self._history_value('ITNE233') + 2.0, places=3)

    def test_the_workbook_total_matches_the_sales_page(self):
        """The two must never disagree — the admin compares them side by side."""
        self._unlock(self.note)
        other = User.objects.create_user('o@x.com', 'pw', name='Omar')
        self._unlock(self.note, user=other)

        sales = self._client(self.admin).get('/api/admin/sales/').data
        wb = self._wb(); ws = wb['Courses']
        self.assertEqual(sales['total_sales'], 2)
        # The workbook column also carries the hand-kept years; strip those and
        # what is left must be exactly what the Sales page reports.
        website_only = (_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITNE233'))
                        - self._history_value('ITNE233'))
        self.assertAlmostEqual(website_only, float(sales['total_revenue']), places=3)


class InsightsSemesterFilterTests(TestCase):
    """Insights can be read one semester at a time."""

    def setUp(self):
        Semester.objects.all().delete()
        self.s10 = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                           is_summer=True)
        self.s11 = Semester.objects.create(label='Semester 11', position=11,
                                           is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITNE233', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=3,
                                           chapter_title='Transport', price=Decimal('2.000'))
        self.tracing = __import__('api.tracing', fromlist=['tracing'])

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def test_sales_can_be_scoped_to_one_semester(self):
        old = User.objects.create_user('old@x.com', 'pw', name='Old')
        Access.objects.create(user=old, note=self.note, semester=self.s10)
        Access.objects.create(user=self.student, note=self.note, semester=self.s11)

        everything = self._client(self.admin).get('/api/admin/sales/').data
        self.assertEqual(everything['total_sales'], 2)

        this_term = self._client(self.admin).get(
            f'/api/admin/sales/?semester={self.s11.id}').data
        self.assertEqual(this_term['total_sales'], 1)
        self.assertEqual(this_term['total_revenue'], '2.000')

    def test_views_can_be_scoped_to_one_semester(self):
        code = self.tracing.code_for(self.student.id, self.note.id)
        DownloadLog.objects.create(user=self.student, note=self.note, code=code,
                                   semester=self.s10)
        DownloadLog.objects.create(user=self.student, note=self.note, code=code,
                                   semester=self.s11)
        DownloadLog.objects.create(user=self.student, note=self.note, code=code,
                                   semester=self.s11)

        rows = self._client(self.admin).get('/api/admin/note-views/').data
        self.assertEqual(next(r for r in rows if r['id'] == self.note.id)['opens'], 3)

        rows = self._client(self.admin).get(
            f'/api/admin/note-views/?semester={self.s11.id}').data
        self.assertEqual(next(r for r in rows if r['id'] == self.note.id)['opens'], 2)

    def test_purchases_follow_the_chosen_semester(self):
        code = self.tracing.code_for(self.student.id, self.note.id)
        DownloadLog.objects.create(user=self.student, note=self.note, code=code,
                                   semester=self.s11)
        Access.objects.create(user=self.student, note=self.note, semester=self.s10)
        rows = self._client(self.admin).get(
            f'/api/admin/note-views/?semester={self.s11.id}').data
        # The open is in Semester 11 but the purchase was in Semester 10.
        self.assertEqual(next(r for r in rows if r['id'] == self.note.id)['purchases'], 0)

    def test_an_unknown_semester_returns_nothing_rather_than_everything(self):
        Access.objects.create(user=self.student, note=self.note, semester=self.s11)
        data = self._client(self.admin).get('/api/admin/sales/?semester=999999').data
        self.assertEqual(data['total_sales'], 0)
        self.assertEqual(self._client(self.admin).get(
            '/api/admin/note-views/?semester=999999').data, [])

    def test_a_download_is_stamped_with_the_current_semester(self):
        Access.objects.create(user=self.student, note=self.note, semester=self.s11)
        pdf = _make_pdf(1)
        with patch('api.views._fetch_file_bytes', return_value=(pdf, 'application/pdf')):
            self.note.pdf_file = 'notes/x.pdf'
            self.note.save(update_fields=['pdf_file'])
            self._client(self.student).get(f'/api/notes/{self.note.id}/download/')
        self.assertEqual(DownloadLog.objects.latest('created_at').semester, self.s11)


class SaleSemesterAgreementTests(TestCase):
    """An order placed in one term and confirmed in the next must land in the
    same semester in the workbook as it does on the Insights Sales page.

    This is the case reported from production: order 26 was placed in
    Semester 10, access was granted in Semester 11, and the workbook filed the
    sale under Semester 10 while the website showed it under Semester 11."""

    def setUp(self):
        Semester.objects.all().delete()
        self.s10 = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                           is_summer=True)
        self.s11 = Semester.objects.create(label='Semester 11', position=11,
                                           is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Global E-business',
                                           price=Decimal('1.500'))

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _wb(self):
        import openpyxl
        resp = self._client(self.admin).get('/api/admin/sales-workbook/')
        return openpyxl.load_workbook(BytesIO(resp.content))

    def _cell(self, ws, row_label, column_label):
        col = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))].index(column_label)
        for row in ws.iter_rows():
            if row[0].value == row_label:
                return row[col].value
        raise AssertionError(f'no row {row_label!r}')

    def _sale_across_the_term_boundary(self):
        """Placed in Semester 10, access granted once Semester 11 had begun."""
        order = Order.objects.create(user=self.student, status='paid', semester=self.s10,
                                     code='NT9000', paid_at=timezone.now())
        OrderItem.objects.create(order=order, note=self.note, course_name='ITIS103',
                                 chapter_number='2', chapter_title='Global E-business',
                                 price=Decimal('1.500'))
        Access.objects.create(user=self.student, note=self.note,
                              granted_by=self.admin, semester=self.s11)
        return order

    def test_the_sale_is_filed_under_the_semester_access_was_granted_in(self):
        self._sale_across_the_term_boundary()
        ws = self._wb()['Courses']
        self.assertEqual(self._cell(ws, 'Semester 11', 'ITIS103'), 1)
        self.assertIsNone(self._cell(ws, 'Semester 10 (Summer)', 'ITIS103'))

    def test_it_still_counts_what_was_actually_paid(self):
        self._sale_across_the_term_boundary()
        wb = self._wb(); ws = wb['Courses']
        history = 560.5      # ITIS103 in the hand-kept record
        self.assertAlmostEqual(_value_of(wb, self._cell(ws, 'Total value of copies sold', 'ITIS103')),
                               history + 1.5, places=3)

    def test_the_revenue_lands_in_the_right_semester_column(self):
        self._sale_across_the_term_boundary()
        ws = self._wb()['semsters']
        self.assertEqual(self._cell(ws, 'Month 1', 'Semester 11'), 1.5)

    def test_a_revoked_unlock_is_dropped_by_both(self):
        # Access revoked: the student no longer holds the copy, so neither the
        # Sales page nor the workbook should still be counting it.
        order = self._sale_across_the_term_boundary()
        Access.objects.filter(user=self.student, note=self.note).delete()
        ws = self._wb()['Courses']
        self.assertIsNone(self._cell(ws, 'Semester 11', 'ITIS103'))
        self.assertIsNone(self._cell(ws, 'Semester 10 (Summer)', 'ITIS103'))
        self.assertEqual(order.status, 'paid')     # the order itself is untouched

    def test_workbook_and_sales_page_agree_semester_by_semester(self):
        self._sale_across_the_term_boundary()
        ws = self._wb()['Courses']
        for semester, label in ((self.s11, 'Semester 11'),
                                (self.s10, 'Semester 10 (Summer)')):
            page = self._client(self.admin).get(
                f'/api/admin/sales/?semester={semester.id}').data
            copies = self._cell(ws, label, 'ITIS103') or 0
            self.assertEqual(copies, page['total_sales'],
                             f'{label}: workbook {copies} vs Sales page '
                             f'{page["total_sales"]}')


class ValueRowIsLiveTests(TestCase):
    """The value row is a formula over the ledger: the hand-kept figure fixed,
    plus a SUMIF of what each website copy was actually worth when it went out.
    A price rise applies to new sales only — history is never revalued."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11,
                                               is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.other   = User.objects.create_user('o@x.com', 'pw', name='Omar')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Ch', price=Decimal('1.000'))

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _wb(self):
        import openpyxl
        resp = self._client(self.admin).get('/api/admin/sales-workbook/')
        return openpyxl.load_workbook(BytesIO(resp.content))

    def _value_cell(self, wb, course):
        ws = wb['Courses']
        col = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))].index(course)
        for row in ws.iter_rows():
            if row[0].value == 'Total value of copies sold':
                return row[col].value
        raise AssertionError('no value row')

    def _resolve(self, wb, formula):
        return _value_of(wb, formula)

    def _unlock(self, user, note):
        resp = self._client(self.admin).post('/api/access/', {'user': user.id, 'note': note.id},
                                             format='json')
        self.assertEqual(resp.status_code, 201)

    def test_value_is_a_formula_over_the_ledger(self):
        self._unlock(self.student, self.note)
        cell = self._value_cell(self._wb(), 'ITIS103')
        self.assertTrue(isinstance(cell, str) and cell.startswith('='), cell)
        self.assertIn("'Sales ledger'", cell)

    def test_a_new_sale_moves_the_value(self):
        wb = self._wb()
        before = self._resolve(wb, self._value_cell(wb, 'ITIS103')) \
            if isinstance(self._value_cell(wb, 'ITIS103'), str) \
            else float(self._value_cell(wb, 'ITIS103'))
        self._unlock(self.student, self.note)
        wb = self._wb()
        after = self._resolve(wb, self._value_cell(wb, 'ITIS103'))
        self.assertAlmostEqual(after - before, 1.0, places=3)

    def test_old_sales_keep_their_price_when_the_price_goes_up(self):
        self._unlock(self.student, self.note)             # sold at 1.000
        self.note.price = Decimal('1.500')                 # price rises
        self.note.save()
        self._unlock(self.other, self.note)                # sold at 1.500
        wb = self._wb()
        history = 560.5                                    # ITIS103 hand-kept value
        self.assertAlmostEqual(self._resolve(wb, self._value_cell(wb, 'ITIS103')),
                               history + 1.0 + 1.5, places=3)

    def test_hand_kept_value_is_the_fixed_part(self):
        self._unlock(self.student, self.note)
        cell = self._value_cell(self._wb(), 'ITIS103')
        self.assertTrue(cell.startswith('=560.5+'), cell)


class CourseNameStandardisationTests(TestCase):
    """Near-duplicate course names are refused at the door, so the record never
    grows a second column for a course it already has."""

    def setUp(self):
        self.admin = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        Course.objects.create(name='ITIS103', college='IT')
        Course.objects.create(name='ACC112 / ACA112', college='Business')

    def _add(self, name):
        c = APIClient(); c.force_authenticate(self.admin)
        return c.post('/api/courses/', {'name': name, 'college': 'IT'}, format='json')

    def test_a_stray_space_is_the_same_course(self):
        resp = self._add('ITIS 103')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('ITIS103', str(resp.data))

    def test_case_does_not_make_a_new_course(self):
        self.assertEqual(self._add('itis103').status_code, 400)

    def test_extra_digits_are_a_typo_not_a_course(self):
        resp = self._add('ITIS10333')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('ITIS103', str(resp.data))

    def test_the_bare_code_of_a_merged_course_is_refused(self):
        resp = self._add('ACC112')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('ACC112 / ACA112', str(resp.data))

    def test_a_genuinely_new_course_is_fine(self):
        self.assertEqual(self._add('ITIS104').status_code, 201)
        self.assertEqual(self._add('LAW106').status_code, 201)

    def test_a_short_code_does_not_block_a_real_one(self):
        Course.objects.create(name='LAW10', college='Law')     # not a full code
        self.assertEqual(self._add('LAW106').status_code, 201)

    def test_whitespace_is_tidied_but_the_name_is_kept(self):
        resp = self._add('  MGT230   /  MGT231 ')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['name'], 'MGT230 / MGT231')

    def test_renaming_a_course_to_itself_is_allowed(self):
        course = Course.objects.get(name='ITIS103')
        c = APIClient(); c.force_authenticate(self.admin)
        resp = c.patch(f'/api/courses/{course.id}/', {'name': 'ITIS103'}, format='json')
        self.assertEqual(resp.status_code, 200)


class ViewsCountEveryStudentOpenTests(TestCase):
    """An open is counted whenever a student opens a chapter, whether or not the
    file can be fingerprinted. Admin opens are deliberately not counted."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11,
                                               is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITNE233', college='IT')
        self.paid    = Note.objects.create(course=self.course, chapter_number=3,
                                           chapter_title='Transport', price=Decimal('2.000'))
        Access.objects.create(user=self.student, note=self.paid, semester=self.sem)

    def _client(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _open(self, user, content, ctype):
        with patch('api.views._fetch_file_bytes', return_value=(content, ctype)):
            self.paid.pdf_file = 'notes/x.bin'
            self.paid.save(update_fields=['pdf_file'])
            return self._client(user).get(f'/api/notes/{self.paid.id}/download/')

    def test_a_student_opening_a_paid_pdf_is_counted(self):
        resp = self._open(self.student, _make_pdf(1), 'application/pdf')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DownloadLog.objects.filter(user=self.student, note=self.paid).count(), 1)

    def test_a_student_opening_a_non_pdf_is_still_counted(self):
        # A slide deck or image can't be fingerprinted, but it was still opened.
        resp = self._open(self.student, b'PK\x03\x04not-a-pdf', 'application/zip')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DownloadLog.objects.filter(user=self.student, note=self.paid).count(), 1)

    def test_the_admin_opening_a_chapter_is_not_counted(self):
        resp = self._open(self.admin, _make_pdf(1), 'application/pdf')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DownloadLog.objects.count(), 0)

    def test_the_open_shows_on_the_views_page_for_its_semester(self):
        self._open(self.student, _make_pdf(1), 'application/pdf')
        rows = self._client(self.admin).get(
            f'/api/admin/note-views/?semester={self.sem.id}').data
        row = next(r for r in rows if r['id'] == self.paid.id)
        self.assertEqual(row['opens'], 1)
        self.assertFalse(row['is_free'])


class PreviewsAreCountedTests(TestCase):
    """Looking at a chapter's blurred sample is counted as a preview — apart from
    opens, never inflating them — because it is the only thing a student can do
    with a paid chapter before buying it."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11,
                                               is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.paid    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Data', price=Decimal('1.500'))
        self.nf      = NoteFile.objects.create(
            note=self.paid, file=SimpleUploadedFile('f.pdf', _make_pdf(4)))
        cache.clear()      # the sample endpoint is throttled

    def _client(self, user=None):
        c = APIClient()
        if user:
            c.force_authenticate(user)
        return c

    def _row(self, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        rows = self._client(self.admin).get(f'/api/admin/note-views/?{query}').data
        return next((r for r in rows if r['id'] == self.paid.id), None)

    def test_a_student_without_access_sampling_a_paid_chapter_is_a_preview(self):
        resp = self._client(self.student).get(f'/api/note-files/{self.nf.id}/sample/')
        self.assertEqual(resp.status_code, 200)
        log = DownloadLog.objects.get()
        self.assertEqual((log.kind, log.user, log.note, log.semester),
                         ('preview', self.student, self.paid, self.sem))
        row = self._row()
        self.assertEqual((row['opens'], row['students'], row['previews']), (0, 0, 1))

    def test_a_guest_preview_is_counted_too(self):
        self._client().get(f'/api/note-files/{self.nf.id}/sample/')
        self.assertEqual(self._row()['previews'], 1)
        self.assertEqual(self._row()['guests'], 0)

    def test_the_admin_previewing_is_not_counted(self):
        self._client(self.admin).get(f'/api/note-files/{self.nf.id}/sample/')
        self.assertEqual(DownloadLog.objects.count(), 0)

    def test_previews_follow_the_semester_filter(self):
        self._client(self.student).get(f'/api/note-files/{self.nf.id}/sample/')
        other = Semester.objects.create(label='Semester 10 (Summer)', position=10)
        self.assertEqual(self._row(semester=self.sem.id)['previews'], 1)
        self.assertIsNone(self._row(semester=other.id))

    def test_an_open_after_buying_is_an_open_not_a_preview(self):
        Access.objects.create(user=self.student, note=self.paid, semester=self.sem)
        with patch('api.views._fetch_file_bytes',
                   return_value=(_make_pdf(1), 'application/pdf')):
            self._client(self.student).get(f'/api/note-files/{self.nf.id}/download/')
        row = self._row()
        self.assertEqual((row['opens'], row['previews']), (1, 0))


class RecordShowsInInsightsTests(TestCase):
    """The semesters before the website come from the hand-kept record, so the
    Sales page can be read for any term and 'all semesters' really is all."""

    def setUp(self):
        Semester.objects.all().delete()
        self.s5  = Semester.objects.create(label='Semester 5', position=5)
        self.s7  = Semester.objects.create(label='Semester 7 (Summer)', position=7,
                                           is_summer=True)
        self.s11 = Semester.objects.create(label='Semester 11', position=11,
                                           is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        # Renamed since the record: the old 'ITIS103' rows must land here.
        self.course  = Course.objects.create(name='ITIS103 / ITIS104',
                                             college='College of Information Technology')
        self.note    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Data', price=Decimal('1.500'))
        self.history = __import__('json').load(
            open(__import__('api.workbook', fromlist=['w']).HISTORY_PATH))

    def _sales(self, semester=None):
        c = APIClient(); c.force_authenticate(self.admin)
        url = '/api/admin/sales/' + (f'?semester={semester.id}' if semester else '')
        return c.get(url).data

    def test_an_old_semester_lists_its_courses_with_copies_but_no_revenue(self):
        data = self._sales(self.s5)
        self.assertEqual(data['total_sales'], 0)          # nothing on the website
        hist = data['history']
        expected = self.history['course_rows']
        entry = next(e for e in expected if e['semester'] == 'Semester 5')
        row = next(r for r in hist['rows'] if r['course_name'] == self.course.name)
        self.assertEqual(row['sales'], entry['copies']['ITIS103'])
        self.assertIsNone(row['revenue'])
        self.assertEqual(row['college'], self.course.college)
        self.assertEqual(hist['revenue'],
                         f"{self.history['semester_revenue']['Semester 5']:.3f}")
        self.assertEqual(hist['copies'],
                         sum(v for v in entry['copies'].values() if isinstance(v, (int, float))))
        self.assertFalse(hist['revenue_by_course'])
        # 'No Pay' is not a course that sold nothing — it is not a row at all.
        self.assertNotIn('LAW303', [r['course_name'] for r in hist['rows']])

    def test_a_summer_has_revenue_but_no_copies(self):
        hist = self._sales(self.s7)['history']
        self.assertEqual(hist['rows'], [])
        self.assertIsNone(hist['copies'])
        self.assertEqual(hist['revenue'],
                         f"{self.history['semester_revenue']['Semester 7 (Summer)']:.3f}")

    def test_the_websites_own_semester_has_no_record(self):
        Access.objects.create(user=self.student, note=self.note, semester=self.s11,
                              price=Decimal('1.500'))
        data = self._sales(self.s11)
        self.assertEqual(data['total_sales'], 1)
        self.assertIsNone(data['history'])

    def test_all_semesters_values_every_course_and_reports_what_it_cannot_split(self):
        hist = self._sales()['history']
        row = next(r for r in hist['rows'] if r['course_name'] == self.course.name)
        self.assertEqual(row['sales'], int(self.history['course_total_copies']['ITIS103']))
        self.assertEqual(row['revenue'], f"{self.history['course_total_value']['ITIS103']:.3f}")
        self.assertEqual(hist['copies'], int(self.history['grand_total_copies']))
        self.assertEqual(hist['revenue'],
                         f"{self.history['semester_revenue_grand_total']:.3f}")
        by_course = sum(float(r['revenue']) for r in hist['rows'])
        self.assertAlmostEqual(float(hist['unallocated']),
                               float(hist['revenue']) - by_course, places=3)
        self.assertTrue(hist['revenue_by_course'])

    def test_a_course_no_longer_in_the_catalogue_still_lands_in_a_college(self):
        # ITCY354 was dropped years ago; ITCY-anything belongs with IT.
        Course.objects.create(name='ITCY201', college='College of Information Technology')
        row = next(r for r in self._sales()['history']['rows'] if r['course_name'] == 'ITCY354')
        self.assertEqual(row['college'], 'College of Information Technology')

    def test_the_record_tab_counts_the_old_copies_too(self):
        c = APIClient(); c.force_authenticate(self.admin)
        data = c.get('/api/admin/semesters/').data
        by_label = {s['label']: s['sales_count'] for s in data['semesters']}
        entry = next(e for e in self.history['course_rows'] if e['semester'] == 'Semester 5')
        self.assertEqual(by_label['Semester 5'],
                         sum(v for v in entry['copies'].values() if isinstance(v, (int, float))))
        self.assertEqual(by_label['Semester 7 (Summer)'], 0)
        Access.objects.create(user=self.student, note=self.note, semester=self.s11,
                              price=Decimal('1.500'))
        data = c.get('/api/admin/semesters/').data
        self.assertEqual(next(s for s in data['semesters']
                              if s['label'] == 'Semester 11')['sales_count'], 1)


class DirectDownloadLinkTests(TestCase):
    """The Download button hands the browser a plain link with a signed token,
    because a link the browser navigates to is the only download that works on
    every phone. The link must be as safe as the header it replaces: bound to
    one student and one file, expiring, and still fingerprinted and logged."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.other   = User.objects.create_user('o@x.com', 'pw', name='Omar')
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.course  = Course.objects.create(name='ITCS342', college='College of Information Technology')
        self.paid    = Note.objects.create(course=self.course, chapter_number=1,
                                           chapter_title='Introduction to analysis: design/of "algorithm"',
                                           price=Decimal('1.000'))
        self.nf      = NoteFile.objects.create(note=self.paid, label='',
                                               file=SimpleUploadedFile('a1b2c3.pdf', _make_pdf(2)))
        self.free    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Free one', price=0)
        self.free_nf = NoteFile.objects.create(note=self.free, label='Lecture slides',
                                               file=SimpleUploadedFile('zz.pdf', _make_pdf(1)))
        Access.objects.create(user=self.student, note=self.paid, semester=self.sem,
                              price=Decimal('1.000'))
        cache.clear()

    def _files(self, note, user=None):
        return _serialize_note(note, user)['files']

    def _fetch(self, link):
        # A plain navigation: no Authorization header at all.
        with patch('api.views._fetch_file_bytes',
                   return_value=(_make_pdf(2), 'application/pdf')):
            return APIClient().get('/api/' + link)

    def test_a_student_with_access_gets_a_tokenised_link_and_nobody_else_does(self):
        link = self._files(self.paid, self.student)[0]['download']
        self.assertTrue(link.startswith(f'note-files/{self.nf.id}/download/?t='))
        self.assertIsNone(self._files(self.paid, self.other)[0]['download'])
        self.assertIsNone(self._files(self.paid)[0]['download'])
        self.assertGreater(self._files(self.paid, self.student)[0]['download_expires'],
                           timezone.now().timestamp())

    def test_a_guest_gets_a_bare_link_to_a_free_chapter(self):
        self.assertEqual(self._files(self.free)[0]['download'],
                         f'note-files/{self.free_nf.id}/download/')

    def test_the_link_downloads_the_file_fingerprinted_logged_and_well_named(self):
        link = self._files(self.paid, self.student)[0]['download']
        resp = self._fetch(link)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        # Saved under a name that means something in a Downloads folder — the
        # course and chapter, with filesystem-hostile characters swept out.
        self.assertIn('filename="ITCS342 Ch.1 - Introduction to analysis design of algorithm.pdf"',
                      resp['Content-Disposition'])
        self.assertTrue(resp['Content-Disposition'].startswith('attachment'))
        # Same stamp and same log row as a header-authenticated download.
        code = __import__('api.tracing', fromlist=['t']).code_for(self.student.id, self.paid.id)
        self.assertIn(code, _page_text(resp.content))
        log = DownloadLog.objects.get()
        self.assertEqual((log.user, log.note, log.kind, log.semester),
                         (self.student, self.paid, 'open', self.sem))

    def test_a_label_names_the_file(self):
        resp = self._fetch(self._files(self.free)[0]['download'])
        self.assertIn('filename="ITCS342 Ch.2 - Lecture slides.pdf"', resp['Content-Disposition'])

    def test_a_forged_or_expired_token_gets_a_readable_page_not_the_file(self):
        link = self._files(self.paid, self.student)[0]['download']
        base, token = link.split('?t=')
        for bad in (token[:-3] + 'xyz', 'garbage', ''):
            resp = self._fetch(f'{base}?t={bad}') if bad else APIClient().get('/api/' + base)
            self.assertNotEqual(resp.status_code, 200, bad)
            self.assertFalse(DownloadLog.objects.exists())
        forged = self._fetch(f'{base}?t={token[:-3]}xyz')
        self.assertEqual(forged.status_code, 403)
        self.assertIn('text/html', forged['Content-Type'])
        self.assertIn('expired', forged.content.decode().lower())
        # Same token, hours later: refused the same way.
        from api import downloads
        with patch('django.core.signing.time.time', return_value=time.time() + downloads.MAX_AGE + 1):
            self.assertEqual(self._fetch(link).status_code, 403)

    def test_a_token_only_opens_the_file_it_was_issued_for(self):
        other_nf = NoteFile.objects.create(note=self.paid, label='Extra',
                                           file=SimpleUploadedFile('b.pdf', _make_pdf(1)))
        link = self._files(self.paid, self.student)[0]['download']       # for self.nf
        token = link.split('?t=')[1]
        resp = self._fetch(f'note-files/{other_nf.id}/download/?t={token}')
        self.assertEqual(resp.status_code, 403)

    def test_a_token_stops_working_once_access_is_revoked(self):
        link = self._files(self.paid, self.student)[0]['download']
        Access.objects.filter(user=self.student).delete()
        self.assertEqual(self._fetch(link).status_code, 403)

    def test_the_admins_own_link_is_never_logged(self):
        link = self._files(self.paid, self.admin)[0]['download']
        self.assertEqual(self._fetch(link).status_code, 200)
        self.assertFalse(DownloadLog.objects.exists())

    def test_legacy_single_file_notes_get_a_link_too(self):
        old = Note.objects.create(course=self.course, chapter_number=3, chapter_title='Legacy',
                                  price=0, pdf_file=SimpleUploadedFile('old.pdf', _make_pdf(1)))
        files = self._files(old, self.student)
        self.assertTrue(files[0]['is_legacy'])
        self.assertEqual(files[0]['download'].split('?')[0], f'notes/{old.id}/download/')
        resp = self._fetch(files[0]['download'])
        self.assertEqual(resp.status_code, 200)
        self.assertIn('filename="ITCS342 Ch.3 - Legacy.pdf"', resp['Content-Disposition'])


class ViewsCountPeopleNotClicksTests(TestCase):
    """The Views page counts readers, not clicks: a student who opens a chapter
    thirty times is one reader. The raw total stays available alongside, so
    heavy re-reading is still visible."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.old     = Semester.objects.create(label='Semester 10 (Summer)', position=10,
                                               is_summer=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.sara    = User.objects.create_user('sara@x.com', 'pw', name='Sara')
        self.omar    = User.objects.create_user('omar@x.com', 'pw', name='Omar')
        self.course  = Course.objects.create(name='ACC112 / ACA112',
                                             college='College of Business Administration')
        self.ch1     = Note.objects.create(course=self.course, chapter_number=1,
                                           chapter_title='Accounting in business', price=0)
        self.tracing = __import__('api.tracing', fromlist=['t'])

    def _open(self, note, user=None, ip='', times=1, kind='open', semester=None):
        for _ in range(times):
            DownloadLog.objects.create(
                user=user, note=note, kind=kind, ip=ip,
                code=self.tracing.code_for(user.id, note.id) if user else '',
                semester=semester or self.sem)

    def _row(self, note, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        c = APIClient(); c.force_authenticate(self.admin)
        data = c.get(f'/api/admin/note-views/?{query}').data
        return next((r for r in data if r['id'] == note.id), None)

    def test_one_student_opening_thirty_times_is_one_reader(self):
        self._open(self.ch1, self.sara, times=30)
        row = self._row(self.ch1)
        self.assertEqual(row['readers'], 1)
        self.assertEqual(row['students'], 1)
        self.assertEqual(row['opens'], 30)     # the re-reading is still visible

    def test_guests_are_counted_by_device_not_by_click(self):
        self._open(self.ch1, None, ip='1.1.1.1', times=9)
        self._open(self.ch1, None, ip='2.2.2.2', times=1)
        row = self._row(self.ch1)
        self.assertEqual((row['guests'], row['readers'], row['opens']), (2, 2, 10))

    def test_students_and_guests_add_up_to_the_readership(self):
        self._open(self.ch1, self.sara, times=4)
        self._open(self.ch1, self.omar, times=2)
        self._open(self.ch1, None, ip='1.1.1.1', times=7)
        row = self._row(self.ch1)
        self.assertEqual((row['students'], row['guests'], row['readers'], row['opens']),
                         (2, 1, 3, 13))

    def test_previews_are_headcounted_the_same_way(self):
        self._open(self.ch1, self.sara, times=5, kind='preview')
        self._open(self.ch1, None, ip='3.3.3.3', times=4, kind='preview')
        row = self._row(self.ch1)
        self.assertEqual(row['previews'], 2)
        self.assertEqual((row['readers'], row['opens']), (0, 0))   # a look is not a read

    def test_a_reader_is_counted_once_inside_the_window_asked_for(self):
        # Same student, both terms. Each term sees one reader; all time sees one too.
        self._open(self.ch1, self.sara, times=3, semester=self.old)
        self._open(self.ch1, self.sara, times=2, semester=self.sem)
        self.assertEqual(self._row(self.ch1, semester=self.old.id)['readers'], 1)
        self.assertEqual(self._row(self.ch1, semester=self.sem.id)['readers'], 1)
        self.assertEqual(self._row(self.ch1)['readers'], 1)
        self.assertEqual(self._row(self.ch1)['opens'], 5)

    def test_every_chapter_of_a_course_comes_back_so_the_page_can_group_them(self):
        ch2 = Note.objects.create(course=self.course, chapter_number=2,
                                  chapter_title='Recording transactions', price=Decimal('1.500'))
        self._open(self.ch1, self.sara, times=20)
        self._open(ch2, self.omar, times=1)
        rows = [self._row(n) for n in (self.ch1, ch2)]
        self.assertEqual([r['course_name'] for r in rows], [self.course.name] * 2)
        self.assertEqual([r['readers'] for r in rows], [1, 1])


class ChapterLastUpdatedTests(TestCase):
    """A chapter records when it last changed, so the admin can see what they
    touched most recently — the publish date alone never answers that."""

    def setUp(self):
        self.admin  = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.course = Course.objects.create(name='ITNE233', college='IT')
        self.note   = Note.objects.create(course=self.course, chapter_number=5,
                                          chapter_title='Network layer', price=Decimal('2.000'))

    def _c(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def _stamp(self):
        self.note.refresh_from_db()
        return self.note.updated_at

    def test_editing_a_chapter_moves_the_stamp(self):
        before = self._stamp()
        resp = self._c().patch(f'/api/notes/{self.note.id}/',
                               {'chapter_title': 'Network layer (Control Plane)'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(self._stamp(), before)

    def test_adding_a_file_moves_the_stamp(self):
        before = self._stamp()
        resp = self._c().post('/api/note-files/', {
            'note': self.note.id,
            'file': SimpleUploadedFile('ch5.pdf', _make_pdf(1)),
        }, format='multipart')
        self.assertEqual(resp.status_code, 201)
        self.assertGreater(self._stamp(), before)

    def test_removing_a_file_moves_the_stamp(self):
        nf = NoteFile.objects.create(note=self.note,
                                     file=SimpleUploadedFile('x.pdf', _make_pdf(1)))
        Note.objects.filter(pk=self.note.pk).update(
            updated_at=timezone.now() - timedelta(days=3))
        before = self._stamp()
        self.assertEqual(self._c().delete(f'/api/note-files/{nf.id}/').status_code, 204)
        self.assertGreater(self._stamp(), before)

    def test_a_student_reading_it_does_not_count_as_a_change(self):
        student = User.objects.create_user('s@x.com', 'pw', name='S')
        Access.objects.create(user=student, note=self.note)
        Note.objects.filter(pk=self.note.pk).update(
            updated_at=timezone.now() - timedelta(days=2))
        before = self._stamp()
        c = APIClient(); c.force_authenticate(student)
        with patch('api.views._fetch_file_bytes',
                   return_value=(_make_pdf(1), 'application/pdf')):
            self.note.pdf_file = 'notes/x.pdf'
            Note.objects.filter(pk=self.note.pk).update(pdf_file='notes/x.pdf')
            c.get(f'/api/notes/{self.note.id}/download/')
        self.assertEqual(self._stamp(), before)

    def test_the_admin_list_reports_it(self):
        row = next(r for r in self._c().get('/api/notes/').data
                   if r['id'] == self.note.id)
        self.assertIsNotNone(row['updated_at'])
        self.assertIn('created_at', row)

    def test_the_backfill_dates_old_chapters_from_their_newest_file(self):
        # What migration 0021 does, run against the same shapes it will meet:
        # a chapter with files takes its newest file's date, one without keeps
        # its publish date, and a file older than the chapter never wins.
        newer = Note.objects.create(course=self.course, chapter_number=6,
                                    chapter_title='With files', price=0)
        bare  = Note.objects.create(course=self.course, chapter_number=7,
                                    chapter_title='No files', price=0)
        recent = timezone.now()
        NoteFile.objects.create(note=newer, file=SimpleUploadedFile('a.pdf', _make_pdf(1)))
        NoteFile.objects.filter(note=newer).update(created_at=recent)
        Note.objects.filter(pk=newer.pk).update(
            created_at=recent - timedelta(days=90), updated_at=None)
        Note.objects.filter(pk=bare.pk).update(
            created_at=recent - timedelta(days=90), updated_at=None)

        newest = {}
        for note_id, created in NoteFile.objects.values_list('note_id', 'created_at'):
            if note_id and (note_id not in newest or created > newest[note_id]):
                newest[note_id] = created
        for pk, created_at in Note.objects.values_list('pk', 'created_at'):
            stamp = newest.get(pk)
            if stamp is None or stamp < created_at:
                stamp = created_at
            Note.objects.filter(pk=pk).update(updated_at=stamp)

        newer.refresh_from_db(); bare.refresh_from_db()
        self.assertEqual(newer.updated_at, recent)          # dated from its file
        self.assertEqual(bare.updated_at, bare.created_at)  # nothing better to say

    def test_last_changed_falls_back_for_a_row_that_predates_the_field(self):
        Note.objects.filter(pk=self.note.pk).update(updated_at=None)
        self.note.refresh_from_db()
        self.assertEqual(self.note.last_changed, self.note.created_at)


class DiscountKindsTests(TestCase):
    """A code takes off a percentage or a flat sum of dinars, and the flat sum
    has to land correctly across several chapters."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.n1 = Note.objects.create(course=self.course, chapter_number=1,
                                      chapter_title='One', price=Decimal('1.500'))
        self.n2 = Note.objects.create(course=self.course, chapter_number=2,
                                      chapter_title='Two', price=Decimal('1.500'))
        self.n3 = Note.objects.create(course=self.course, chapter_number=3,
                                      chapter_title='Three', price=Decimal('2.000'))
        cache.clear()

    def _c(self, user=None):
        c = APIClient(); c.force_authenticate(user or self.student); return c

    def _order(self, notes, code=None):
        body = {'note_ids': [n.id for n in notes], 'code': 'REF123'}
        if code:
            body['discount_code'] = code
        return self._c().post('/api/orders/', body, format='json')

    def test_a_percentage_code_works_as_before(self):
        DiscountCode.objects.create(code='TEN', kind='percent', percent=10)
        resp = self._order([self.n1, self.n3], 'TEN')          # 3.500
        self.assertEqual(resp.status_code, 201)
        order = Order.objects.get()
        self.assertEqual((order.subtotal, order.discount_amount, order.total),
                         (Decimal('3.500'), Decimal('0.350'), Decimal('3.150')))

    def test_a_flat_amount_code_takes_exactly_that_many_dinars(self):
        DiscountCode.objects.create(code='ONEBD', kind='amount', amount=Decimal('1.000'))
        resp = self._order([self.n1, self.n3], 'ONEBD')        # 3.500
        self.assertEqual(resp.status_code, 201)
        order = Order.objects.get()
        self.assertEqual((order.discount_amount, order.total),
                         (Decimal('1.000'), Decimal('2.500')))

    def test_a_flat_amount_never_exceeds_the_basket(self):
        DiscountCode.objects.create(code='BIG', kind='amount', amount=Decimal('5.000'))
        self._order([self.n1], 'BIG')                          # basket 1.500
        order = Order.objects.get()
        self.assertEqual((order.discount_amount, order.total),
                         (Decimal('1.500'), Decimal('0.000')))  # free, never credit

    def test_the_flat_amount_is_shared_across_chapters_and_adds_up_exactly(self):
        # 1.000 off a 5.000 basket of 1.5 / 1.5 / 2.0 — the classic case where
        # naive rounding leaves the lines a fils away from the order total.
        DiscountCode.objects.create(code='ONEBD', kind='amount', amount=Decimal('1.000'))
        self._order([self.n1, self.n2, self.n3], 'ONEBD')
        order = Order.objects.get()
        nets = order.line_nets()
        self.assertEqual(sum(nets.values()), order.total)
        self.assertEqual(sorted(nets.values()),
                         [Decimal('1.200'), Decimal('1.200'), Decimal('1.600')])

    def test_an_odd_split_still_adds_up_to_the_order_total(self):
        odd = Note.objects.create(course=self.course, chapter_number=4,
                                  chapter_title='Odd', price=Decimal('0.333'))
        DiscountCode.objects.create(code='ODD', kind='amount', amount=Decimal('0.777'))
        self._order([self.n1, self.n2, odd], 'ODD')
        order = Order.objects.get()
        self.assertEqual(sum(order.line_nets().values()), order.total)

    def test_confirming_the_order_freezes_the_discounted_price_per_chapter(self):
        DiscountCode.objects.create(code='ONEBD', kind='amount', amount=Decimal('1.000'))
        self._order([self.n1, self.n2, self.n3], 'ONEBD')
        order = Order.objects.get()
        self._c(self.admin).patch(f'/api/admin/orders/{order.id}/',
                                  {'status': 'paid'}, format='json')
        prices = sorted(Access.objects.filter(user=self.student)
                        .values_list('price', flat=True))
        self.assertEqual(prices, [Decimal('1.200'), Decimal('1.200'), Decimal('1.600')])
        self.assertEqual(sum(prices), order.total)

    def test_insights_and_the_workbook_report_the_same_money(self):
        from . import workbook
        DiscountCode.objects.create(code='ONEBD', kind='amount', amount=Decimal('1.000'))
        self._order([self.n1, self.n2, self.n3], 'ONEBD')
        order = Order.objects.get()
        self._c(self.admin).patch(f'/api/admin/orders/{order.id}/',
                                  {'status': 'paid'}, format='json')

        sales = self._c(self.admin).get('/api/admin/sales/').data
        self.assertEqual(Decimal(sales['total_revenue']), order.total)
        self.assertEqual(sales['total_discounted_sales'], 3)
        ledger = sum(s.value for s in workbook._collect_sales())
        self.assertEqual(ledger, order.total)

    def test_the_student_is_told_the_money_before_checking_out(self):
        DiscountCode.objects.create(code='ONEBD', kind='amount', amount=Decimal('1.000'))
        data = self._c().post('/api/discount/validate/',
                              {'code': 'ONEBD', 'note_ids': [self.n1.id, self.n3.id]},
                              format='json').data
        self.assertEqual((data['discount'], data['subtotal'], data['total']),
                         ('1.000', '3.500', '2.500'))
        self.assertEqual(data['label'], 'BD 1.000 off')

    def test_a_code_must_actually_discount_something(self):
        c = self._c(self.admin)
        self.assertEqual(c.post('/api/admin/discounts/',
                                {'code': 'NOAMT', 'kind': 'amount', 'amount': '0'},
                                format='json').status_code, 400)
        self.assertEqual(c.post('/api/admin/discounts/',
                                {'code': 'BADPCT', 'kind': 'percent', 'percent': 0},
                                format='json').status_code, 400)
        self.assertEqual(c.post('/api/admin/discounts/',
                                {'code': 'OK5', 'kind': 'amount', 'amount': '0.500'},
                                format='json').status_code, 201)


class DiscountMinimumSpendTests(TestCase):
    """'Spend BD 5 or more to use this code' — enforced wherever it is checked,
    not only in the screen that offered it."""

    def setUp(self):
        Semester.objects.all().delete()
        Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.cheap = Note.objects.create(course=self.course, chapter_number=1,
                                         chapter_title='Cheap', price=Decimal('1.500'))
        self.dear  = Note.objects.create(course=self.course, chapter_number=2,
                                         chapter_title='Dear', price=Decimal('6.000'))
        DiscountCode.objects.create(code='FIVER', kind='amount', amount=Decimal('1.000'),
                                    min_subtotal=Decimal('5.000'))
        cache.clear()

    def _c(self):
        c = APIClient(); c.force_authenticate(self.student); return c

    def test_a_basket_under_the_minimum_is_refused_with_the_figure(self):
        resp = self._c().post('/api/discount/validate/',
                              {'code': 'FIVER', 'note_ids': [self.cheap.id]}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('5.000', resp.data['detail'])
        self.assertIn('1.500', resp.data['detail'])

    def test_a_basket_over_the_minimum_is_allowed(self):
        resp = self._c().post('/api/discount/validate/',
                              {'code': 'FIVER', 'note_ids': [self.dear.id]}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['discount'], '1.000')

    def test_checkout_refuses_it_too_even_if_the_page_offered_it(self):
        # The screen can be stale or tampered with; the order is where it counts.
        resp = self._c().post('/api/orders/', {
            'note_ids': [self.cheap.id], 'code': 'REF', 'discount_code': 'FIVER',
        }, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_the_minimum_is_measured_before_the_discount_not_after(self):
        # 6.000 basket, 1.000 off → 5.000 paid. Qualifying is about the basket.
        exact = DiscountCode.objects.create(code='EXACT', kind='amount',
                                            amount=Decimal('1.000'),
                                            min_subtotal=Decimal('6.000'))
        self.assertIsNone(exact.reason_invalid(timezone.now(), self.student,
                                               Decimal('6.000')))


class DiscountReservedForStudentsTests(TestCase):
    """A code can be reserved for named students by email."""

    def setUp(self):
        Semester.objects.all().delete()
        Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin  = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.sara   = User.objects.create_user('sara@x.com', 'pw', name='Sara')
        self.omar   = User.objects.create_user('omar@x.com', 'pw', name='Omar')
        self.course = Course.objects.create(name='ITIS103', college='IT')
        self.note   = Note.objects.create(course=self.course, chapter_number=1,
                                          chapter_title='One', price=Decimal('2.000'))
        self.code = DiscountCode.objects.create(code='FORSARA', kind='percent', percent=50,
                                                allowed_emails=['sara@x.com'])
        cache.clear()

    def _c(self, user):
        c = APIClient(); c.force_authenticate(user); return c

    def _validate(self, user):
        return self._c(user).post('/api/discount/validate/',
                                  {'code': 'FORSARA', 'note_ids': [self.note.id]},
                                  format='json')

    def test_the_named_student_can_use_it(self):
        self.assertEqual(self._validate(self.sara).status_code, 200)

    def test_anyone_else_cannot(self):
        resp = self._validate(self.omar)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('not available on your account', resp.data['detail'])

    def test_checkout_refuses_it_for_anyone_else(self):
        resp = self._c(self.omar).post('/api/orders/', {
            'note_ids': [self.note.id], 'code': 'REF', 'discount_code': 'FORSARA',
        }, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_an_empty_list_means_open_to_everyone(self):
        DiscountCode.objects.create(code='OPEN', kind='percent', percent=10)
        resp = self._c(self.omar).post('/api/discount/validate/',
                                       {'code': 'OPEN', 'note_ids': [self.note.id]},
                                       format='json')
        self.assertEqual(resp.status_code, 200)

    def test_emails_are_matched_however_they_were_typed(self):
        resp = self._c(self.admin).post('/api/admin/discounts/', {
            'code': 'MIXED', 'kind': 'percent', 'percent': 20,
            'allowed_emails': '  Sara@X.com , OMAR@x.com\nsara@x.com ',
        }, format='json')
        self.assertEqual(resp.status_code, 201)
        # Lowercased, deduplicated, order kept.
        self.assertEqual(resp.data['allowed_emails'], ['sara@x.com', 'omar@x.com'])

    def test_a_typo_in_an_email_is_refused(self):
        resp = self._c(self.admin).post('/api/admin/discounts/', {
            'code': 'TYPO', 'kind': 'percent', 'percent': 20,
            'allowed_emails': ['not-an-email'],
        }, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_the_admin_is_shown_which_emails_have_no_account(self):
        resp = self._c(self.admin).post('/api/admin/discounts/', {
            'code': 'GHOST', 'kind': 'percent', 'percent': 20,
            'allowed_emails': ['sara@x.com', 'nobody@x.com'],
        }, format='json')
        self.assertEqual(resp.data['unknown_emails'], ['nobody@x.com'])

    def test_a_reserved_code_still_works_once_the_student_registers_later(self):
        code = DiscountCode.objects.create(code='FUTURE', kind='percent', percent=25,
                                           allowed_emails=['newcomer@x.com'])
        newcomer = User.objects.create_user('newcomer@x.com', 'pw', name='New')
        self.assertTrue(code.allows(newcomer))


class DiscountEditingTests(TestCase):
    """An active code can be changed, and one that has run out can be brought
    back — 'Expired' is an end date in the past and 'Used up' is a cap that has
    been reached, neither of which the on/off switch touches."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.course  = Course.objects.create(name='ITIS103', college='IT')
        self.note    = Note.objects.create(course=self.course, chapter_number=1,
                                           chapter_title='One', price=Decimal('2.000'))
        self.code = DiscountCode.objects.create(code='TEST', kind='amount',
                                                amount=Decimal('0.500'),
                                                min_subtotal=Decimal('2.000'))
        cache.clear()

    def _c(self, user=None):
        c = APIClient(); c.force_authenticate(user or self.admin); return c

    def _edit(self, **patch):
        return self._c().patch(f'/api/admin/discounts/{self.code.id}/', patch, format='json')

    def _usable(self):
        resp = self._c(self.student).post('/api/discount/validate/',
                                          {'code': 'TEST', 'note_ids': [self.note.id]},
                                          format='json')
        return resp.status_code == 200, resp.data

    def test_an_active_code_can_be_changed(self):
        resp = self._edit(kind='percent', percent=25, amount='0.000',
                          min_subtotal=None, allowed_emails='')
        self.assertEqual(resp.status_code, 200)
        self.code.refresh_from_db()
        self.assertEqual((self.code.kind, self.code.percent, self.code.min_subtotal),
                         ('percent', 25, None))
        ok, data = self._usable()
        self.assertTrue(ok)
        self.assertEqual(data['discount'], '0.500')      # 25% of 2.000

    def test_keeping_the_same_code_name_is_not_a_duplicate(self):
        self.assertEqual(self._edit(code='TEST', amount='0.750').status_code, 200)

    def test_an_expired_code_comes_back_when_the_end_date_is_cleared(self):
        self.code.valid_until = timezone.now() - timedelta(days=1)
        self.code.save(update_fields=['valid_until'])
        ok, data = self._usable()
        self.assertFalse(ok)
        self.assertIn('expired', data['detail'].lower())

        self.assertEqual(self._edit(active=True, valid_until=None).status_code, 200)
        self.assertTrue(self._usable()[0])

    def test_a_used_up_code_comes_back_when_the_cap_is_cleared(self):
        other = User.objects.create_user('o@x.com', 'pw', name='O')
        DiscountRedemption.objects.create(code=self.code, user=other)
        self.code.max_uses = 1
        self.code.save(update_fields=['max_uses'])
        ok, data = self._usable()
        self.assertFalse(ok)
        self.assertIn('usage limit', data['detail'].lower())

        self.assertEqual(self._edit(active=True, max_uses=None).status_code, 200)
        self.assertTrue(self._usable()[0])

    def test_reactivating_leaves_the_rest_of_the_code_alone(self):
        self.code.valid_until = timezone.now() - timedelta(days=1)
        self.code.allowed_emails = ['s@x.com']
        self.code.save()
        self._edit(active=True, valid_until=None)
        self.code.refresh_from_db()
        self.assertEqual(self.code.amount, Decimal('0.500'))
        self.assertEqual(self.code.min_subtotal, Decimal('2.000'))
        self.assertEqual(self.code.allowed_emails, ['s@x.com'])

    def test_editing_a_code_never_rewrites_an_order_already_placed_with_it(self):
        self._c(self.student).post('/api/orders/', {
            'note_ids': [self.note.id], 'code': 'REF', 'discount_code': 'TEST',
        }, format='json')
        order = Order.objects.get()
        self.assertEqual(order.discount_amount, Decimal('0.500'))

        self._edit(amount='1.900')
        order.refresh_from_db()
        # The order kept what the student was actually given.
        self.assertEqual((order.discount_amount, order.total),
                         (Decimal('0.500'), Decimal('1.500')))

    def test_switching_to_an_amount_without_naming_one_is_refused(self):
        pct = DiscountCode.objects.create(code='PCT', kind='percent', percent=10)
        resp = self._c().patch(f'/api/admin/discounts/{pct.id}/',
                               {'kind': 'amount'}, format='json')
        self.assertEqual(resp.status_code, 400)
        pct.refresh_from_db()
        self.assertEqual(pct.kind, 'percent')            # unchanged

    def test_a_student_cannot_edit_a_code(self):
        resp = self._c(self.student).patch(f'/api/admin/discounts/{self.code.id}/',
                                           {'amount': '9.000'}, format='json')
        self.assertEqual(resp.status_code, 403)


class ReviewPromptTests(TestCase):
    """After paying, a student is asked what they thought — once, about the
    course they bought, and not again until they buy something else."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara Ali')
        self.course  = Course.objects.create(name='ITNE233', college='IT')
        self.other   = Course.objects.create(name='ITIS103', college='IT')
        self.n1 = Note.objects.create(course=self.course, chapter_number=1,
                                      chapter_title='One', price=Decimal('2.000'))
        self.n2 = Note.objects.create(course=self.course, chapter_number=2,
                                      chapter_title='Two', price=Decimal('2.000'))
        self.n3 = Note.objects.create(course=self.other, chapter_number=1,
                                      chapter_title='Solo', price=Decimal('1.500'))
        cache.clear()

    def _c(self, user=None):
        c = APIClient(); c.force_authenticate(user or self.student); return c

    def _buy_and_confirm(self, notes):
        self._c().post('/api/orders/', {'note_ids': [n.id for n in notes],
                                        'code': 'REF'}, format='json')
        order = Order.objects.filter(user=self.student).order_by('-id').first()
        self._c(self.admin).patch(f'/api/admin/orders/{order.id}/',
                                  {'status': 'paid'}, format='json')
        return order

    def _prompt(self):
        return self._c().get('/api/testimonials/prompt/').data

    def test_nobody_is_asked_before_they_have_paid(self):
        self.assertFalse(self._prompt()['ask'])
        self._c().post('/api/orders/', {'note_ids': [self.n1.id], 'code': 'R'},
                       format='json')
        self.assertFalse(self._prompt()['ask'])      # placed, not yet paid

    def test_paying_asks_about_the_course_they_bought_most_of(self):
        self._buy_and_confirm([self.n1, self.n2, self.n3])
        data = self._prompt()
        self.assertTrue(data['ask'])
        self.assertEqual(data['course'], 'ITNE233')  # two chapters beats one
        self.assertEqual(data['chapters'], 3)

    def test_saying_not_now_puts_it_away(self):
        self._buy_and_confirm([self.n1])
        self.assertTrue(self._prompt()['ask'])
        self.assertFalse(self._c().post('/api/testimonials/prompt/').data['ask'])
        self.assertFalse(self._prompt()['ask'])

    def test_buying_again_asks_again(self):
        self._buy_and_confirm([self.n1])
        self._c().post('/api/testimonials/prompt/')          # not now
        self.assertFalse(self._prompt()['ask'])
        self._buy_and_confirm([self.n3])                      # a new purchase
        self.assertTrue(self._prompt()['ask'])

    def test_writing_a_review_stops_the_asking(self):
        self._buy_and_confirm([self.n1])
        self._c().post('/api/testimonials/submit/',
                       {'text': 'Really clear notes, thank you.', 'course': 'ITNE233',
                        'rating': 5}, format='json')
        self.assertFalse(self._prompt()['ask'])

    def test_a_guest_is_never_asked(self):
        self.assertEqual(APIClient().get('/api/testimonials/prompt/').status_code, 401)

    def test_the_unlocked_email_asks_too(self):
        with patch('api.emails._send_async') as send:
            self._buy_and_confirm([self.n1])
        html = send.call_args_list[-1].args[0]['html']
        self.assertIn('would you tell us how they went', html)


class TestimonialPublishingTests(TestCase):
    """What the public sees: only approved reviews, credited the way the
    student asked, matched to the course they are about."""

    def setUp(self):
        self.admin = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.sara  = User.objects.create_user('sara@x.com', 'pw', name='Sara Ali',
                                              college='College of Information Technology')
        self.omar  = User.objects.create_user('omar@x.com', 'pw', name='Omar Noor')
        # The catalogue renamed this course since Sara reviewed it.
        self.course = Course.objects.create(name='ITIS103 / ITIS104', college='IT')
        self.paid = Note.objects.create(course=self.course, chapter_number=2,
                                        chapter_title='Data', price=Decimal('1.500'))
        Access.objects.create(user=self.sara, note=self.paid, price=Decimal('1.500'))
        cache.clear()

    def _c(self, user=None):
        c = APIClient()
        if user:
            c.force_authenticate(user)
        return c

    def _make(self, user, **kw):
        kw.setdefault('text', 'These notes saved my exam week, genuinely.')
        kw.setdefault('approved', True)
        return Testimonial.objects.create(user=user, **kw)

    def _public(self, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        return self._c().get(f'/api/testimonials/?{query}').data

    def test_only_approved_reviews_are_public(self):
        self._make(self.sara, approved=False)
        self.assertEqual(len(self._public()), 0)
        self._make(self.omar, approved=True)
        self.assertEqual(len(self._public()), 1)

    def test_a_student_is_credited_only_as_they_chose(self):
        full = self._make(self.sara, name_style='full')
        first = self._make(self.omar, name_style='first')
        anon = self._make(self.omar, name_style='anonymous')
        names = {t['id']: t['user_name'] for t in self._public()}
        self.assertEqual(names[full.id], 'Sara Ali')
        self.assertEqual(names[first.id], 'Omar')
        self.assertEqual(names[anon.id], 'A Notati student')
        # The real name is never in the public payload for an anonymous review.
        body = self._c().get('/api/testimonials/').content.decode()
        self.assertNotIn('Omar Noor', body)

    def test_reviews_are_matched_to_a_course_even_after_it_is_renamed(self):
        hit = self._make(self.sara, course='ITIS103')
        self._make(self.omar, course='ITNE233')
        rows = self._public(course='ITIS103 / ITIS104')
        self.assertEqual([t['id'] for t in rows], [hit.id])

    def test_a_buyer_of_that_course_is_marked_verified(self):
        mine = self._make(self.sara, course='ITIS103')     # Sara owns a chapter
        theirs = self._make(self.omar, course='ITIS103')   # Omar owns nothing
        flags = {t['id']: t['verified'] for t in self._public()}
        self.assertTrue(flags[mine.id])
        self.assertFalse(flags[theirs.id])

    def test_featured_reviews_lead(self):
        old = self._make(self.sara, featured=True)
        self._make(self.omar)
        self.assertEqual(self._public()[0]['id'], old.id)

    def test_a_rating_is_kept_and_has_to_be_sensible(self):
        c = self._c(self.sara)
        ok = c.post('/api/testimonials/submit/',
                    {'text': 'Clear and to the point, thanks.', 'rating': 5},
                    format='json')
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(Testimonial.objects.get(id=ok.data['id']).rating, 5)
        self.assertEqual(c.post('/api/testimonials/submit/',
                                {'text': 'Good notes all round.', 'rating': 9},
                                format='json').status_code, 400)

    def test_a_review_arrives_unapproved_however_it_is_sent(self):
        resp = self._c(self.sara).post('/api/testimonials/submit/',
                                       {'text': 'Trying to self-approve here.',
                                        'approved': True, 'featured': True},
                                       format='json')
        self.assertEqual(resp.status_code, 201)
        t = Testimonial.objects.get(id=resp.data['id'])
        self.assertFalse(t.approved)
        self.assertFalse(t.featured)

    def test_a_one_word_review_is_refused(self):
        resp = self._c(self.sara).post('/api/testimonials/submit/',
                                       {'text': 'Good'}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_the_admin_can_approve_feature_unapprove_and_fix_a_typo(self):
        t = self._make(self.sara, approved=False, text='Grate notes, very helpfull.')
        c = self._c(self.admin)
        url = f'/api/admin/testimonials/{t.id}/'
        self.assertEqual(c.patch(url, {'approved': True, 'featured': True,
                                       'text': 'Great notes, very helpful.'},
                                 format='json').status_code, 200)
        t.refresh_from_db()
        self.assertEqual((t.approved, t.featured, t.text),
                         (True, True, 'Great notes, very helpful.'))
        c.patch(url, {'approved': False}, format='json')
        t.refresh_from_db()
        self.assertFalse(t.approved)
        self.assertEqual(len(self._public()), 0)

    def test_a_student_cannot_approve_or_feature_anything(self):
        t = self._make(self.sara, approved=False)
        resp = self._c(self.omar).patch(f'/api/admin/testimonials/{t.id}/',
                                        {'approved': True}, format='json')
        self.assertEqual(resp.status_code, 403)


class UserProfilePageTests(TestCase):
    """Clicking a student opens everything known about them — and the money
    on that page has to be the same money the Sales page attributes to them."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem = Semester.objects.create(label='Semester 11', position=11,
                                           is_current=True)
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin',
                                              role='admin')
        self.student = User.objects.create_user('sara@x.com', 'pw', name='Sara',
                                                phone='3300 0000', college='IT')
        self.course = Course.objects.create(name='ITNE233', college='IT')
        self.one = Note.objects.create(course=self.course, chapter_number=1,
                                       chapter_title='Routing', price=Decimal('2.000'))
        self.two = Note.objects.create(course=self.course, chapter_number=2,
                                       chapter_title='Switching', price=Decimal('3.000'))
        self.free = Note.objects.create(course=self.course, chapter_number=3,
                                        chapter_title='Intro', price=Decimal('0'))

    def _admin(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def _profile(self, user=None):
        resp = self._admin().get(f'/api/admin/users/{(user or self.student).id}/profile/')
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def _paid_order(self, notes, discount=Decimal('0')):
        """A paid order for `notes`, with the grants it would have created."""
        subtotal = sum(n.price for n in notes)
        order = Order.objects.create(user=self.student, semester=self.sem,
                                     status='paid', subtotal=subtotal,
                                     discount_amount=discount,
                                     total=subtotal - discount,
                                     paid_at=timezone.now())
        for n in notes:
            OrderItem.objects.create(order=order, note=n, course_name=n.course.name,
                                     chapter_number=str(n.chapter_number),
                                     chapter_title=n.chapter_title, price=n.price)
        nets = order.line_nets()
        for it in order.items.all():
            Access.objects.create(user=self.student, note=it.note, semester=self.sem,
                                  price=nets[it.pk])
        return order

    # ── who they are ──────────────────────────────────────────────────────

    def test_it_shows_the_contact_details_the_list_hides(self):
        data = self._profile()
        self.assertEqual(data['name'], 'Sara')
        self.assertEqual(data['email'], 'sara@x.com')
        self.assertEqual(data['phone'], '3300 0000')
        self.assertEqual(data['college'], 'IT')

    def test_a_student_who_has_bought_nothing_reads_as_zero_not_as_an_error(self):
        data = self._profile()
        self.assertEqual(data['spend']['total'], '0.000')
        self.assertEqual(data['spend']['paid_chapters'], 0)
        self.assertEqual(data['chapters'], [])
        self.assertIsNone(data['spend']['last_purchase'])

    def test_only_an_admin_can_open_someone_elses_page(self):
        c = APIClient(); c.force_authenticate(self.student)
        self.assertEqual(c.get(f'/api/admin/users/{self.student.id}/profile/').status_code, 403)
        self.assertEqual(APIClient().get(f'/api/admin/users/{self.student.id}/profile/').status_code, 401)

    def test_an_unknown_id_is_a_404_rather_than_a_crash(self):
        self.assertEqual(self._admin().get('/api/admin/users/999999/profile/').status_code, 404)

    # ── what they own ─────────────────────────────────────────────────────

    def test_it_lists_the_paid_chapters_with_what_each_one_cost(self):
        self._paid_order([self.one, self.two])
        data = self._profile()
        self.assertEqual([c['chapter_title'] for c in data['chapters']],
                         ['Routing', 'Switching'])
        self.assertEqual([c['paid'] for c in data['chapters']], ['2.000', '3.000'])
        self.assertEqual(data['spend']['total'], '5.000')
        self.assertEqual(data['spend']['paid_chapters'], 2)

    def test_a_free_chapter_is_never_counted_as_a_purchase(self):
        # Free chapters need no grant, but one can survive a price drop.
        Access.objects.create(user=self.student, note=self.free, semester=self.sem)
        data = self._profile()
        self.assertEqual(data['chapters'], [])
        self.assertEqual(data['spend']['total'], '0.000')
        self.assertEqual(data['spend']['free_chapters_held'], 1)

    def test_a_discount_is_reflected_in_what_the_student_actually_paid(self):
        self._paid_order([self.one, self.two], discount=Decimal('1.000'))
        data = self._profile()
        self.assertEqual(data['spend']['total'], '4.000')      # 5.000 − 1.000
        self.assertEqual(data['spend']['list_total'], '5.000')
        self.assertEqual(data['spend']['saved'], '1.000')
        # The discount is spread over the lines, not dumped on one of them.
        self.assertEqual([c['paid'] for c in data['chapters']], ['1.600', '2.400'])

    def test_a_hand_unlocked_chapter_says_so_and_is_valued_at_its_frozen_price(self):
        Access.objects.create(user=self.student, note=self.one, semester=self.sem,
                              price=Decimal('2.000'), granted_by=self.admin)
        data = self._profile()
        self.assertEqual(data['chapters'][0]['source'], 'hand')
        self.assertEqual(data['spend']['total'], '2.000')

    def test_a_later_price_rise_does_not_revalue_a_sale_already_made(self):
        self._paid_order([self.one])
        self.one.price = Decimal('9.000')
        self.one.save()
        data = self._profile()
        self.assertEqual(data['spend']['total'], '2.000')      # what they paid
        self.assertEqual(data['spend']['list_total'], '9.000')  # what it costs now

    # ── the number has to match the Sales page ────────────────────────────

    def test_the_total_matches_what_the_sales_page_attributes_to_this_student(self):
        self._paid_order([self.one, self.two], discount=Decimal('1.000'))
        Access.objects.create(user=self.student, note=self.free, semester=self.sem)
        profile = self._profile()
        sales = self._admin().get('/api/admin/sales/').data
        # Sara is the only buyer, so the whole page is hers.
        self.assertEqual(profile['spend']['total'], sales['total_revenue'])
        self.assertEqual(profile['spend']['paid_chapters'], sales['total_sales'])

    # ── orders and activity ───────────────────────────────────────────────

    def test_a_pending_order_is_shown_but_is_not_money_in_the_bank(self):
        Order.objects.create(user=self.student, semester=self.sem, status='pending',
                             subtotal=Decimal('2.000'), total=Decimal('2.000'))
        data = self._profile()
        self.assertEqual(data['spend']['orders_pending'], 1)
        self.assertEqual(data['spend']['orders_paid'], 0)
        self.assertEqual(data['spend']['total'], '0.000')
        self.assertEqual([o['status'] for o in data['orders']], ['pending'])

    def test_reading_is_counted_by_chapter_not_by_click(self):
        for _ in range(3):
            DownloadLog.objects.create(user=self.student, note=self.one, kind='open')
        DownloadLog.objects.create(user=self.student, note=self.two, kind='preview')
        data = self._profile()
        self.assertEqual(data['activity']['opens'], 3)
        self.assertEqual(data['activity']['chapters_opened'], 1)
        self.assertEqual(data['activity']['previews'], 1)
        self.assertIsNotNone(data['activity']['last_seen'])

    def test_their_review_is_shown_even_before_it_is_approved(self):
        Testimonial.objects.create(user=self.student, text='Saved my semester, truly.',
                                   course='ITNE233', rating=5, approved=False)
        data = self._profile()
        self.assertEqual(data['review']['rating'], 5)
        self.assertFalse(data['review']['approved'])

    def test_the_whole_page_is_one_request_not_one_per_chapter(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        self._paid_order([self.one, self.two])
        c = self._admin()
        with CaptureQueriesContext(connection) as ctx:
            c.get(f'/api/admin/users/{self.student.id}/profile/')
        # Generous, but it catches a loop over chapters or orders.
        self.assertLess(len(ctx.captured_queries), 15, len(ctx.captured_queries))


class SubmissionIsAllOrNothingTests(TestCase):
    """A submission the admin can see must have a file in it.

    Six of the first seven real submissions arrived empty: the Upload row was
    written first and the files were sent afterwards, so when the second step
    failed the row stayed. The student saw an error and tried again — one of
    them four times — and the admin opened an inbox full of submissions with
    nothing inside them."""

    def setUp(self):
        self.student = User.objects.create_user('sara@x.com', 'pw', name='Sara')
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin',
                                              role='admin')

    def _c(self, user=None):
        c = APIClient(); c.force_authenticate(user or self.student); return c

    def _form(self, files=None, labels=None):
        data = {'title': 'ACC231 - Ch.1: Demand for Audit', 'description': '',
                'college': 'College of Business Administration',
                'course_name': 'ACC231', 'chapter_number': '1',
                'chapter_title': 'Demand for Audit'}
        if files:
            data['files'] = files
        if labels:
            data['file_labels'] = labels
        return data

    def _pdf(self, name='notes.pdf', size=1024):
        return SimpleUploadedFile(name, b'x' * size, content_type='application/pdf')

    # ── the happy path ────────────────────────────────────────────────────

    def test_the_file_arrives_with_the_submission_in_one_request(self):
        resp = self._c().post('/api/uploads/', self._form(files=[self._pdf()]),
                              format='multipart')
        self.assertEqual(resp.status_code, 201, resp.data)
        upload = Upload.objects.get(pk=resp.data['id'])
        self.assertEqual(upload.files.count(), 1)
        self.assertEqual(resp.data['file_count'], 1)

    def test_several_files_keep_the_labels_they_were_sent_with(self):
        resp = self._c().post('/api/uploads/',
                              self._form(files=[self._pdf('a.pdf'), self._pdf('b.pdf')],
                                         labels=['Slides', 'Reading']),
                              format='multipart')
        self.assertEqual(resp.status_code, 201, resp.data)
        upload = Upload.objects.get(pk=resp.data['id'])
        self.assertEqual([f.label for f in upload.files.all()], ['Slides', 'Reading'])

    # ── the failure that actually happened ────────────────────────────────

    def test_a_file_the_storage_refuses_leaves_no_submission_behind(self):
        before = Upload.objects.count()
        with patch.object(UploadFile.objects, 'create',
                          side_effect=OSError('Cloudinary said no')):
            resp = self._c().post('/api/uploads/', self._form(files=[self._pdf()]),
                                  format='multipart')
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(Upload.objects.count(), before)   # nothing left behind

    def test_the_admin_is_not_emailed_about_a_submission_that_failed(self):
        with patch('api.views._alert_admin_of_activity') as alert:
            with patch.object(UploadFile.objects, 'create',
                              side_effect=OSError('Cloudinary said no')):
                self._c().post('/api/uploads/', self._form(files=[self._pdf()]),
                               format='multipart')
            alert.assert_not_called()

    def test_the_admin_is_emailed_once_the_files_are_safely_stored(self):
        with patch('api.views._alert_admin_of_activity') as alert:
            self._c().post('/api/uploads/', self._form(files=[self._pdf()]),
                           format='multipart')
            self.assertEqual(alert.call_count, 1)

    # ── saying no early, and saying why ───────────────────────────────────

    def test_a_file_over_the_limit_is_refused_before_anything_is_written(self):
        big = SimpleUploadedFile('huge.pdf', b'x' * (11 * 1024 * 1024),
                                 content_type='application/pdf')
        before = Upload.objects.count()
        resp = self._c().post('/api/uploads/', self._form(files=[big]),
                              format='multipart')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('11.0 MB', resp.data['detail'])
        self.assertIn('10 MB', resp.data['detail'])
        self.assertEqual(Upload.objects.count(), before)

    def test_every_bad_file_is_named_at_once_not_one_per_attempt(self):
        big = SimpleUploadedFile('huge.pdf', b'x' * (11 * 1024 * 1024),
                                 content_type='application/pdf')
        wrong = SimpleUploadedFile('notes.txt', b'hello', content_type='text/plain')
        resp = self._c().post('/api/uploads/', self._form(files=[big, wrong]),
                              format='multipart')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('huge.pdf', resp.data['detail'])
        self.assertIn('notes.txt', resp.data['detail'])

    def test_a_file_type_we_cannot_use_is_refused(self):
        bad = SimpleUploadedFile('notes.exe', b'MZ', content_type='application/exe')
        resp = self._c().post('/api/uploads/', self._form(files=[bad]),
                              format='multipart')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('.pdf', resp.data['detail'])

    def test_an_empty_file_is_refused(self):
        empty = SimpleUploadedFile('notes.pdf', b'', content_type='application/pdf')
        resp = self._c().post('/api/uploads/', self._form(files=[empty]),
                              format='multipart')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('empty', resp.data['detail'])

    # ── what the admin sees ───────────────────────────────────────────────

    def test_the_admin_list_reports_how_many_files_each_submission_has(self):
        self._c().post('/api/uploads/',
                       self._form(files=[self._pdf('a.pdf'), self._pdf('b.pdf')]),
                       format='multipart')
        rows = self._c(self.admin).get('/api/uploads/').data
        rows = rows['results'] if isinstance(rows, dict) else rows
        self.assertEqual(rows[0]['file_count'], 2)

    def test_an_empty_submission_is_reported_as_empty_not_hidden(self):
        # The six real ones are kept deliberately: they are the only record
        # that a student tried and we lost it. The list has to say so.
        orphan = Upload.objects.create(user=self.student, title='Empty one')
        rows = self._c(self.admin).get('/api/uploads/').data
        rows = rows['results'] if isinstance(rows, dict) else rows
        mine = next(r for r in rows if r['id'] == orphan.pk)
        self.assertEqual(mine['file_count'], 0)

    def test_nothing_deletes_an_empty_submission_behind_the_admins_back(self):
        orphan = Upload.objects.create(user=self.student, title='Empty one')
        Upload.objects.filter(pk=orphan.pk).update(
            created_at=timezone.now() - timedelta(days=2))
        self._c(self.admin).get('/api/uploads/')
        self._c(self.admin).get('/api/uploads/')
        self.assertTrue(Upload.objects.filter(pk=orphan.pk).exists())

    # ── attaching a file afterwards ───────────────────────────────────────

    def test_you_cannot_bolt_a_file_onto_someone_elses_submission(self):
        other = User.objects.create_user('omar@x.com', 'pw', name='Omar')
        mine = Upload.objects.create(user=self.student, title='Mine')
        resp = self._c(other).post('/api/upload-files/',
                                   {'upload': mine.pk, 'file': self._pdf(), 'label': ''},
                                   format='multipart')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(mine.files.count(), 0)

    def test_adding_a_file_later_is_held_to_the_same_limit(self):
        mine = Upload.objects.create(user=self.student, title='Mine')
        big = SimpleUploadedFile('huge.pdf', b'x' * (11 * 1024 * 1024),
                                 content_type='application/pdf')
        resp = self._c().post('/api/upload-files/',
                              {'upload': mine.pk, 'file': big, 'label': ''},
                              format='multipart')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(mine.files.count(), 0)

    def test_adding_a_file_to_your_own_submission_still_works(self):
        mine = Upload.objects.create(user=self.student, title='Mine')
        resp = self._c().post('/api/upload-files/',
                              {'upload': mine.pk, 'file': self._pdf(), 'label': 'Extra'},
                              format='multipart')
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(mine.files.count(), 1)


class ReadingAFileInATabTests(TestCase):
    """Preview opens the file in a browser tab through our server, as a plain
    link. That is what makes it work on a phone — and the admin's Edit screen
    used to link straight to Cloudinary instead, which this account refuses:
    an empty 401 that Safari shows as a blank white page."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem     = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.other   = User.objects.create_user('o@x.com', 'pw', name='Omar')
        self.admin   = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.course  = Course.objects.create(name='ITIS103', college='College of Information Technology')
        self.paid    = Note.objects.create(course=self.course, chapter_number=2,
                                           chapter_title='Global e-business', price=Decimal('1.500'))
        self.notes   = NoteFile.objects.create(note=self.paid, label='',
                                               file=SimpleUploadedFile('ch2.pdf', _make_pdf(2)))
        self.qbank   = NoteFile.objects.create(note=self.paid, label='Questions',
                                               file=SimpleUploadedFile('ch2q.pdf', _make_pdf(1)))
        Access.objects.create(user=self.student, note=self.paid, semester=self.sem,
                              price=Decimal('1.500'))
        cache.clear()

    def _get(self, link):
        with patch('api.views._fetch_file_bytes',
                   return_value=(_make_pdf(2), 'application/pdf')):
            return APIClient().get('/api/' + link)

    def _admin_file_rows(self):
        c = APIClient(); c.force_authenticate(self.admin)
        rows = c.get(f'/api/note-files/?note={self.paid.id}').data
        return rows['results'] if isinstance(rows, dict) else rows

    def test_inline_asks_the_browser_to_show_the_file_not_save_it(self):
        link = _serialize_note(self.paid, self.student)['files'][0]['download']
        shown = self._get(link + '&inline=1')
        saved = self._get(link)
        self.assertEqual(shown.status_code, 200)
        self.assertTrue(shown['Content-Disposition'].startswith('inline'))
        self.assertTrue(saved['Content-Disposition'].startswith('attachment'))

    def test_the_admin_gets_a_preview_link_for_every_file_and_it_opens(self):
        rows = self._admin_file_rows()
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertTrue(row['preview'].startswith(f"note-files/{row['id']}/download/?t="))
            self.assertTrue(row['preview'].endswith('&inline=1'))
            resp = self._get(row['preview'])
            self.assertEqual(resp.status_code, 200, row)
            self.assertTrue(resp['Content-Disposition'].startswith('inline'))

    def test_the_admin_preview_never_goes_to_cloudinary_directly(self):
        for row in self._admin_file_rows():
            self.assertNotIn('cloudinary', row['preview'])

    def test_a_student_without_the_chapter_gets_no_preview_link(self):
        c = APIClient(); c.force_authenticate(self.other)
        rows = c.get(f'/api/note-files/?note={self.paid.id}').data
        rows = rows['results'] if isinstance(rows, dict) else rows
        self.assertTrue(all(r['preview'] is None for r in rows))

    def test_every_file_of_a_chapter_can_be_sampled_not_just_the_first(self):
        files = _serialize_note(self.paid)['files']
        self.assertEqual(len(files), 2)
        with patch('api.views._fetch_file_bytes',
                   return_value=(_make_pdf(4), 'application/pdf')):
            for f in files:
                resp = APIClient().get(f"/api/note-files/{f['id']}/sample/")
                self.assertEqual(resp.status_code, 200, f)
                self.assertEqual(resp['Content-Type'], 'application/pdf')


class InsightsLoadFastTests(TestCase):
    """Insights waited on the semester list before any tab could fetch, and
    that list cost one query per semester. 'current' lets the tabs start at
    once; the list costs the same however many terms there are."""

    def setUp(self):
        Semester.objects.all().delete()
        self.admin = User.objects.create_user('a@x.com', 'pw', name='A', role='admin')
        self.student = User.objects.create_user('s@x.com', 'pw', name='Sara')
        self.old = Semester.objects.create(label='Semester 10', position=10)
        self.now = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        course = Course.objects.create(name='ITNE233', college='IT')
        self.ch1 = Note.objects.create(course=course, chapter_number=1, chapter_title='A',
                                       price=Decimal('1.000'))
        self.ch2 = Note.objects.create(course=course, chapter_number=2, chapter_title='B',
                                       price=Decimal('1.000'))
        Access.objects.create(user=self.student, note=self.ch1, semester=self.old, price=Decimal('1.000'))
        Access.objects.create(user=self.student, note=self.ch2, semester=self.now, price=Decimal('1.000'))
        DownloadLog.objects.create(user=self.student, note=self.ch1, kind='open', semester=self.old)
        DownloadLog.objects.create(user=self.student, note=self.ch2, kind='open', semester=self.now)

    def _c(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def test_current_means_the_current_semester_for_sales(self):
        by_current = self._c().get('/api/admin/sales/?semester=current').data
        by_id = self._c().get(f'/api/admin/sales/?semester={self.now.id}').data
        self.assertEqual(by_current['total_sales'], 1)
        self.assertEqual(by_current['total_revenue'], by_id['total_revenue'])

    def test_current_means_the_current_semester_for_views(self):
        rows = self._c().get('/api/admin/note-views/?semester=current').data
        self.assertEqual([r['id'] for r in rows], [self.ch2.id])

    def test_the_semester_list_counts_every_term_as_it_did_one_by_one(self):
        # The grouped count must agree with the old per-semester count it
        # replaced — serializing without the grouped figures takes that path.
        from .serializers import SemesterSerializer
        data = self._c().get('/api/admin/semesters/').data
        for row in data['semesters']:
            one_by_one = SemesterSerializer(Semester.objects.get(pk=row['id'])).data
            self.assertEqual(row['sales_count'], one_by_one['sales_count'], row['label'])
        self.assertEqual(data['current']['label'], 'Semester 11')

    def test_the_semester_list_does_not_grow_a_query_per_semester(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection

        def cost():
            with CaptureQueriesContext(connection) as ctx:
                self._c().get('/api/admin/semesters/')
            return len(ctx.captured_queries)

        few = cost()
        for i in range(12, 30):
            Semester.objects.create(label=f'Semester {i}', position=i)
        self.assertEqual(cost(), few)



class WinbackCampaignTests(TestCase):
    """Students who signed up and never bought get one email with a code of
    their own. The rules that matter: nobody who has bought, nobody who said
    stop, nobody twice — and the money it brings in is counted."""

    def setUp(self):
        Semester.objects.all().delete()
        self.sem = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        self.course = Course.objects.create(name='ITNE233', college='IT')
        self.other_course = Course.objects.create(name='ACC112', college='Business')
        self.paid = Note.objects.create(course=self.course, chapter_number=1,
                                        chapter_title='Routing', price=Decimal('1.500'))
        self.free = Note.objects.create(course=self.course, chapter_number=2,
                                        chapter_title='Intro', price=Decimal('0'))
        self.acc = Note.objects.create(course=self.other_course, chapter_number=1,
                                       chapter_title='Basics', price=Decimal('0'))
        mk = lambda e, n: User.objects.create_user(e, 'pw', name=n)
        self.reader = mk('reader@x.com', 'Reem Ali')            # opened chapters → previewed
        self.cold = mk('cold@x.com', 'Omar Saleh')               # never opened → cold
        self.cancelled = mk('cancel@x.com', 'Huda Isa')          # cancelled order → WhatsApp
        self.cancelled.phone = '3300 1111'; self.cancelled.save()
        self.buyer = mk('buyer@x.com', 'Bader')                  # paid order → excluded
        self.handed = mk('hand@x.com', 'Hamad')                  # unlocked by hand → excluded
        self.freeonly = mk('free@x.com', 'Fatima')               # free-chapter grant only → not a buyer
        self.quit = mk('quit@x.com', 'Qassim')                   # opted out → excluded
        self.quit.marketing_opt_out = True; self.quit.save()
        self.gone = mk('gone@x.com', 'Ghazi')                    # inactive → excluded
        self.gone.is_active = False; self.gone.save()
        # The reader looked at ITNE233 three times and ACC112 once.
        for _ in range(3):
            DownloadLog.objects.create(user=self.reader, note=self.free, kind='open')
        DownloadLog.objects.create(user=self.reader, note=self.acc, kind='preview')
        Order.objects.create(user=self.cancelled, status='cancelled',
                             subtotal=Decimal('1.500'), total=Decimal('1.500'))
        Order.objects.create(user=self.buyer, status='paid', subtotal=Decimal('1.500'),
                             total=Decimal('1.500'), paid_at=timezone.now())
        Access.objects.create(user=self.handed, note=self.paid, semester=self.sem,
                              price=Decimal('1.500'))
        Access.objects.create(user=self.freeonly, note=self.free, semester=self.sem)
        cache.clear()

    def _c(self, user=None):
        c = APIClient(); c.force_authenticate(user or self.admin); return c

    def _send(self, errors=None):
        """POST the campaign with the email provider stubbed out."""
        def fake(messages):
            self.sent_messages = messages
            return errors(messages) if errors else [''] * len(messages)
        with patch('api.emails.send_campaign_batch', side_effect=fake):
            return self._c().post('/api/admin/campaigns/winback/', {}, format='json')

    # ── who is in it ──────────────────────────────────────────────────────

    def test_the_audience_is_exactly_the_students_who_never_bought(self):
        data = self._c().get('/api/admin/campaigns/winback/').data
        emails = {r['email'] for r in data['audience']}
        self.assertEqual(emails, {'reader@x.com', 'cold@x.com', 'cancel@x.com', 'free@x.com'})
        self.assertEqual(data['total'], 4)

    def test_each_student_is_put_in_the_right_group(self):
        data = self._c().get('/api/admin/campaigns/winback/').data
        seg = {r['email']: r['segment'] for r in data['audience']}
        self.assertEqual(seg['reader@x.com'], 'previewed')
        self.assertEqual(seg['cold@x.com'], 'cold')
        self.assertEqual(seg['cancel@x.com'], 'cancelled')
        self.assertEqual(data['counts'], {'previewed': 1, 'cold': 2, 'cancelled': 1})

    def test_the_course_named_is_the_one_they_looked_at_most(self):
        data = self._c().get('/api/admin/campaigns/winback/').data
        reader = next(r for r in data['audience'] if r['email'] == 'reader@x.com')
        self.assertEqual(reader['course'], 'ITNE233')

    def test_the_preview_shows_both_emails_before_anything_is_sent(self):
        data = self._c().get('/api/admin/campaigns/winback/').data
        self.assertIn('ITNE233', data['previews']['previewed']['subject'])
        self.assertIn('free chapters', data['previews']['cold']['html'])
        self.assertEqual(Campaign.objects.count(), 0)
        self.assertEqual(DiscountCode.objects.count(), 0)

    def test_only_an_admin_can_see_or_send_it(self):
        c = APIClient(); c.force_authenticate(self.reader)
        self.assertEqual(c.get('/api/admin/campaigns/winback/').status_code, 403)
        self.assertEqual(c.post('/api/admin/campaigns/winback/').status_code, 403)

    # ── the codes ─────────────────────────────────────────────────────────

    def test_every_student_gets_a_code_that_only_they_can_use_once(self):
        self.assertEqual(self._send().status_code, 201)
        for r in CampaignRecipient.objects.select_related('code', 'user'):
            self.assertEqual(r.code.percent, 20)
            self.assertEqual(r.code.allowed_emails, [r.user.email])
            self.assertEqual(r.code.max_uses, 1)
        self.assertEqual(len({r.code.code for r in CampaignRecipient.objects.all()}), 4)

    def test_codes_last_until_the_end_of_the_tenth_day_in_bahrain(self):
        self._send()
        until = timezone.localtime(Campaign.objects.get().valid_until)
        today = timezone.localtime(timezone.now()).date()
        self.assertEqual(until.date(), today + timedelta(days=10))
        self.assertEqual((until.hour, until.minute), (23, 59))

    def test_a_code_works_for_its_student_and_nobody_else(self):
        self._send()
        code = CampaignRecipient.objects.get(user=self.reader).code.code
        mine = self._c(self.reader).post('/api/discount/validate/',
                                         {'code': code, 'note_ids': [self.paid.id]}, format='json')
        theirs = self._c(self.cold).post('/api/discount/validate/',
                                         {'code': code, 'note_ids': [self.paid.id]}, format='json')
        self.assertEqual(mine.status_code, 200, mine.data)
        self.assertEqual(mine.data['discount'], '0.300')
        self.assertEqual(theirs.status_code, 400)

    def test_personal_codes_stay_out_of_the_discounts_list(self):
        DiscountCode.objects.create(code='TERM', percent=10)
        self._send()
        rows = self._c().get('/api/admin/discounts/').data
        rows = rows['results'] if isinstance(rows, dict) else rows
        self.assertEqual([r['code'] for r in rows], ['TERM'])

    # ── sending ───────────────────────────────────────────────────────────

    def test_emails_go_to_readers_and_cold_but_not_to_whatsapp_leads(self):
        resp = self._send()
        self.assertEqual({m['to'] for m in self.sent_messages},
                         {'reader@x.com', 'cold@x.com', 'free@x.com'})
        self.assertEqual(resp.data['sent'], 3)
        self.assertEqual(resp.data['campaign']['stats']['whatsapp'], 1)

    def test_each_email_carries_its_own_code_a_shop_link_and_an_unsubscribe_link(self):
        self._send()
        for m in self.sent_messages:
            code = CampaignRecipient.objects.get(user__email=m['to']).code.code
            self.assertIn(code, m['html'])
            self.assertIn(f'?code={code}', m['html'])
            self.assertIn('/unsubscribe/?t=', m['unsubscribe_url'])
            self.assertIn(m['unsubscribe_url'], m['html'])

    def test_the_reader_is_told_about_the_course_they_looked_at(self):
        self._send()
        m = next(m for m in self.sent_messages if m['to'] == 'reader@x.com')
        self.assertEqual(m['subject'], '20% off your ITNE233 notes')
        self.assertIn('ITNE233', m['html'])

    def test_a_double_click_does_not_send_a_second_campaign(self):
        self._send()
        again = self._send()
        self.assertEqual(again.status_code, 409)
        self.assertEqual(Campaign.objects.count(), 1)

    def test_a_later_run_reaches_whoever_matches_then(self):
        """No limit: run it again and everyone who still never bought gets it."""
        self._send()
        Campaign.objects.update(created_at=timezone.now() - timedelta(days=30))
        later = self._send()
        self.assertEqual(later.status_code, 201)
        self.assertEqual(later.data['campaign']['stats']['recipients'], 4)

    def test_those_who_had_it_before_can_be_left_out(self):
        self._send()
        Campaign.objects.update(created_at=timezone.now() - timedelta(days=30))
        newbie = User.objects.create_user('new@x.com', 'pw', name='Nada')
        preview = self._c().get('/api/admin/campaigns/winback/?skip_previous=1').data
        self.assertEqual([r['email'] for r in preview['audience']], ['new@x.com'])
        self.assertEqual(preview['facts']['had_it_before'], 4)
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)):
            resp = self._c().post('/api/admin/campaigns/winback/', {'skip_previous': True},
                                  format='json')
        self.assertEqual([r['email'] for r in resp.data['campaign']['recipients']],
                         [newbie.email])
        self.assertEqual(resp.data['campaign']['filters'], {'skip_previous': True})

    def test_a_failed_email_can_be_sent_again_without_mailing_the_others_twice(self):
        first = self._send(errors=lambda ms: ['Rate limited' if m['to'] == 'cold@x.com' else ''
                                              for m in ms])
        self.assertEqual(first.data['failed'], 1)
        cid = first.data['campaign']['id']
        self.assertEqual(first.data['campaign']['stats']['not_emailed'], 1)
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as send:
            retry = self._c().post(f'/api/admin/campaigns/{cid}/send/')
        self.assertEqual([m['to'] for m in send.call_args[0][0]], ['cold@x.com'])
        self.assertEqual(retry.data['sent'], 1)
        self.assertEqual(retry.data['campaign']['stats']['not_emailed'], 0)

    def test_without_an_email_key_nothing_crashes_and_every_send_is_marked_failed(self):
        with self.settings(RESEND_API_KEY=''):
            resp = self._c().post('/api/admin/campaigns/winback/', {}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['sent'], 0)
        self.assertEqual(resp.data['failed'], 3)
        self.assertTrue(CampaignRecipient.objects.filter(email_error__icontains='not configured').exists())

    def test_the_batch_sender_splits_large_sends_into_hundreds(self):
        from . import emails
        msgs = [{'to': f'{i}@x.com', 'subject': 's', 'html': 'h', 'unsubscribe_url': 'u'}
                for i in range(150)]
        fake = __import__('types').SimpleNamespace(api_key='', Batch=__import__('types').SimpleNamespace(
            send=lambda payload: calls.append(len(payload))))
        calls = []
        with self.settings(RESEND_API_KEY='k'), patch.dict('sys.modules', {'resend': fake}):
            out = emails.send_campaign_batch(msgs)
        self.assertEqual(calls, [100, 50])
        self.assertEqual(out, [''] * 150)

    # ── unsubscribing ─────────────────────────────────────────────────────

    def test_the_unsubscribe_link_works_without_logging_in(self):
        self._send()
        link = next(m['unsubscribe_url'] for m in self.sent_messages if m['to'] == 'cold@x.com')
        token = link.split('?t=')[1]
        resp = APIClient().get(f'/api/unsubscribe/?t={token}')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'will not get offers', resp.content)
        self.cold.refresh_from_db()
        self.assertTrue(self.cold.marketing_opt_out)

    def test_mail_apps_can_unsubscribe_with_one_click(self):
        from .campaigns import unsubscribe_token
        resp = APIClient().post(f'/api/unsubscribe/?t={unsubscribe_token(self.cold)}')
        self.assertEqual(resp.status_code, 200)
        self.cold.refresh_from_db()
        self.assertTrue(self.cold.marketing_opt_out)

    def test_a_forged_unsubscribe_link_changes_nothing(self):
        resp = APIClient().get(f'/api/unsubscribe/?t={self.cold.pk}:forged')
        self.assertEqual(resp.status_code, 400)
        self.cold.refresh_from_db()
        self.assertFalse(self.cold.marketing_opt_out)

    def test_someone_who_unsubscribed_is_skipped_by_a_retry_and_by_broadcasts(self):
        first = self._send(errors=lambda ms: ['x'] * len(ms))
        self.cold.marketing_opt_out = True; self.cold.save()
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as send:
            self._c().post(f"/api/admin/campaigns/{first.data['campaign']['id']}/send/")
        self.assertNotIn('cold@x.com', [m['to'] for m in send.call_args[0][0]])
        with patch('api.emails.send_support_email') as mail:
            self._c().post('/api/admin/broadcast-email/', {'subject': 's', 'message': 'm'}, format='json')
        self.assertNotIn('cold@x.com', [c.args[0] for c in mail.call_args_list])
        self.assertIn('reader@x.com', [c.args[0] for c in mail.call_args_list])

    # ── what it earned ────────────────────────────────────────────────────

    def test_a_purchase_with_a_campaign_code_is_counted_as_the_campaigns(self):
        resp = self._send()
        code = CampaignRecipient.objects.get(user=self.reader).code
        order = Order.objects.create(user=self.reader, status='paid', subtotal=Decimal('1.500'),
                                     discount_code=code.code, discount_amount=Decimal('0.300'),
                                     total=Decimal('1.200'), paid_at=timezone.now())
        DiscountRedemption.objects.create(code=code, user=self.reader, order=order)
        data = self._c().get('/api/admin/campaigns/').data[0]
        self.assertEqual(data['stats']['buyers'], 1)
        self.assertEqual(data['stats']['revenue'], '1.200')
        reader = next(r for r in data['recipients'] if r['email'] == 'reader@x.com')
        self.assertTrue(reader['used'])

    def test_the_whatsapp_leads_come_with_their_phone_and_code(self):
        self._send()
        data = self._c().get('/api/admin/campaigns/').data[0]
        lead = next(r for r in data['recipients'] if r['segment'] == 'cancelled')
        self.assertEqual(lead['phone'], '3300 1111')
        self.assertTrue(lead['code'].startswith('HELLO-'))
        self.assertIsNone(lead['emailed_at'])


class WinbackScalesTests(TestCase):
    """The first real send was cut off: making 71 codes one row at a time took
    over two hundred round trips to the database. The work must not grow with
    the number of students."""

    def setUp(self):
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')

    def _students(self, n, start=0):
        for i in range(start, start + n):
            User.objects.create_user(f's{i}@x.com', 'pw', name=f'Student {i}')

    def _cost(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        from . import campaigns
        with CaptureQueriesContext(connection) as q:
            c = campaigns.create_winback(self.admin)
            with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)):
                campaigns.send_pending(c)
        return len(q.captured_queries), c

    def test_making_and_sending_costs_the_same_for_5_students_or_50(self):
        self._students(5)
        small, c1 = self._cost()
        self._students(50, start=100)
        large, c2 = self._cost()
        self.assertEqual(c1.recipients.count(), 5)
        self.assertEqual(c2.recipients.count(), 55)   # the first 5 still never bought
        self.assertEqual(small, large)
        self.assertLess(large, 25)

    def test_every_bulk_made_code_is_unique_and_tied_to_its_student(self):
        self._students(40)
        _, c = self._cost()
        rows = list(c.recipients.select_related('code', 'user'))
        self.assertEqual(len({r.code.code for r in rows}), 40)
        for r in rows:
            self.assertEqual(r.code.allowed_emails, [r.user.email])
            self.assertIsNotNone(r.emailed_at)


class CampaignLibraryTests(TestCase):
    """The ready-made campaigns: each finds its students from the live data,
    the offer can be changed, and any of them can be narrowed by year and
    college."""

    def setUp(self):
        Semester.objects.all().delete()
        self.old = Semester.objects.create(label='Semester 10', position=10)
        self.cur = Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        self.c1 = Course.objects.create(name='ITNE110 / ITCE101', college='IT')
        self.c3 = Course.objects.create(name='ITCS342', college='IT')
        self.law = Course.objects.create(name='LAW227', college='Law')
        mk = lambda course, n, price='1.000': Note.objects.create(
            course=course, chapter_number=n, chapter_title=f'Ch {n}', price=Decimal(price))
        self.n1 = [mk(self.c1, i) for i in (1, 2, 3)]
        self.n3 = [mk(self.c3, i) for i in (1, 2)]
        self.nl = [mk(self.law, 1), mk(self.law, 2, '0')]
        u = lambda e, n, college='': User.objects.create_user(e, 'pw', name=n, college=college)
        self.never = u('never@x.com', 'Nora', 'IT')
        self.lapsed = u('lapsed@x.com', 'Layla', 'IT')
        self.partial = u('partial@x.com', 'Pari', 'IT')
        self.loyal = u('loyal@x.com', 'Lulu', 'Law')
        self.reviewer = u('rev@x.com', 'Rana', 'IT')

        def own(user, notes, sem):
            for n in notes:
                Access.objects.create(user=user, note=n, semester=sem, price=n.price)

        def orders(user, k, sem):
            for _ in range(k):
                Order.objects.create(user=user, status='paid', semester=sem, subtotal=1, total=1,
                                     paid_at=timezone.now())

        own(self.lapsed, self.n3, self.old); orders(self.lapsed, 1, self.old)
        own(self.partial, self.n1[:1], self.cur); orders(self.partial, 1, self.cur)
        own(self.loyal, self.nl[:1], self.cur); orders(self.loyal, 3, self.cur)
        own(self.reviewer, self.n3, self.cur); orders(self.reviewer, 1, self.cur)
        Testimonial.objects.create(user=self.reviewer, text='Great', course='ITCS342')
        cache.clear()

    def _c(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def _who(self, kind, query=''):
        data = self._c().get(f'/api/admin/campaigns/{kind}/{query}').data
        return {r['email'] for r in data['audience']}, data

    def test_the_library_lists_every_campaign_with_its_live_count(self):
        rows = {r['kind']: r for r in self._c().get('/api/admin/campaigns/templates/').data}
        self.assertEqual(set(rows), {'winback', 'lapsed', 'finish', 'loyal', 'reviewer', 'semester',
                                     'finals', 'midterms'})
        self.assertEqual(rows['winback']['count'], 1)
        self.assertEqual(rows['semester']['count'], 5)
        # Live: one more student signs up, the count follows.
        User.objects.create_user('late@x.com', 'pw', name='Late')
        rows = {r['kind']: r for r in self._c().get('/api/admin/campaigns/templates/').data}
        self.assertEqual(rows['winback']['count'], 2)

    def test_each_campaign_finds_its_students(self):
        self.assertEqual(self._who('lapsed')[0], {'lapsed@x.com'})
        self.assertEqual(self._who('finish')[0], {'partial@x.com'})
        self.assertEqual(self._who('loyal')[0], {'loyal@x.com'})
        self.assertEqual(self._who('reviewer')[0], {'rev@x.com'})
        self.assertEqual(len(self._who('semester')[0]), 5)

    def test_a_lapsed_buyer_who_buys_again_drops_out(self):
        Order.objects.create(user=self.lapsed, status='paid', semester=self.cur,
                             subtotal=1, total=1, paid_at=timezone.now())
        self.assertEqual(self._who('lapsed')[0], set())

    def test_finish_your_course_says_how_far_they_got(self):
        _, data = self._who('finish')
        row = data['audience'][0]
        self.assertEqual((row['course'], row['detail']), ('ITNE110 / ITCE101', '1 of 3'))
        mail = data['previews']['main']
        self.assertIn('ITNE110 / ITCE101', mail['subject'])
        self.assertIn('1 of the 3 chapters', mail['html'])

    def test_the_year_comes_from_the_course_code(self):
        from .campaigns import course_level
        self.assertEqual(course_level('ITNE110 / ITCE101'), 1)
        self.assertEqual(course_level('ITIS213'), 2)
        self.assertEqual(course_level('ITCS342'), 3)
        self.assertEqual(course_level('ITCY493'), 4)
        self.assertEqual(course_level('MGMT 233'), 2)
        self.assertIsNone(course_level('BU6007'))
        self.assertIsNone(course_level('E-commerce: Digital Markets'))
        years = {r['email']: r['year'] for r in self._who('semester')[1]['audience']}
        self.assertEqual(years, {'never@x.com': None, 'lapsed@x.com': 3, 'partial@x.com': 1,
                                 'loyal@x.com': 2, 'rev@x.com': 3})

    def test_a_student_who_bought_nothing_is_placed_by_what_they_opened(self):
        DownloadLog.objects.create(user=self.never, note=self.n3[0], kind='preview')
        years = {r['email']: r['year'] for r in self._who('winback')[1]['audience']}
        self.assertEqual(years['never@x.com'], 3)

    def test_any_campaign_can_be_narrowed_by_year_and_college(self):
        self.assertEqual(self._who('semester', '?years=3')[0], {'lapsed@x.com', 'rev@x.com'})
        self.assertEqual(self._who('semester', '?years=1|unknown')[0],
                         {'partial@x.com', 'never@x.com'})
        self.assertEqual(self._who('semester', '?colleges=Law')[0], {'loyal@x.com'})
        who, data = self._who('semester', '?years=3&colleges=IT')
        self.assertEqual(who, {'lapsed@x.com', 'rev@x.com'})
        self.assertEqual(data['facts']['all'], 5)
        self.assertEqual(data['facts']['years'], {'unknown': 1, '3': 2, '1': 1, '2': 1})

    def test_the_offer_can_be_changed_before_sending(self):
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as send:
            resp = self._c().post('/api/admin/campaigns/loyal/',
                                  {'percent': 25, 'days': 3}, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        r = CampaignRecipient.objects.select_related('code').get()
        self.assertEqual(r.code.percent, 25)
        self.assertTrue(r.code.code.startswith('THANKS-'))
        self.assertEqual(timezone.localtime(r.code.valid_until).date(),
                         timezone.localtime(timezone.now()).date() + timedelta(days=3))
        self.assertEqual(send.call_args[0][0][0]['subject'], 'A thank-you from Notati: 25% off')

    def test_a_silly_offer_is_refused(self):
        for body in ({'percent': 0}, {'percent': 95}, {'days': 0}, {'years': ['7']}):
            resp = self._c().post('/api/admin/campaigns/semester/', body, format='json')
            self.assertEqual(resp.status_code, 400, body)
        self.assertEqual(Campaign.objects.count(), 0)

    def test_narrowing_is_kept_on_the_campaign_and_only_they_get_it(self):
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as send:
            resp = self._c().post('/api/admin/campaigns/semester/',
                                  {'years': [3], 'colleges': ['IT']}, format='json')
        self.assertEqual({m['to'] for m in send.call_args[0][0]}, {'lapsed@x.com', 'rev@x.com'})
        self.assertEqual(resp.data['campaign']['filters'], {'years': [3], 'colleges': ['IT']})
        self.assertEqual(resp.data['campaign']['title'], 'Semester start')

    def test_nobody_matching_sends_nothing(self):
        resp = self._c().post('/api/admin/campaigns/loyal/', {'colleges': ['Medicine']},
                              format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Campaign.objects.count(), 0)

    def test_every_campaign_email_renders(self):
        for kind in ('winback', 'lapsed', 'finish', 'loyal', 'reviewer', 'semester'):
            data = self._c().get(f'/api/admin/campaigns/{kind}/').data
            for mail in data['previews'].values():
                self.assertIn('-XXXXX', mail['html'])
                self.assertIn(f"{data['percent']}% off", mail['html'])

    def test_an_unknown_campaign_is_not_found(self):
        self.assertEqual(self._c().get('/api/admin/campaigns/nope/').status_code, 404)

    def test_only_an_admin_can_use_it(self):
        c = APIClient(); c.force_authenticate(self.never)
        self.assertEqual(c.get('/api/admin/campaigns/templates/').status_code, 403)
        self.assertEqual(c.post('/api/admin/campaigns/semester/').status_code, 403)


class FinalsCampaignTests(TestCase):
    """Finals: students who own part of a course with an exam coming get 20%
    off to complete the set, 3 days before the exam, the code lasting until
    the end of the exam day."""

    def setUp(self):
        Semester.objects.all().delete()
        Semester.objects.create(label='Semester 11', position=11, is_current=True)
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        self.net = Course.objects.create(name='ITNE110 / ITCE101', college='IT')
        self.acc = Course.objects.create(name='ACC112 / ACA112', college='Business')
        self.none = Course.objects.create(name='E-commerce: Digital Markets', college='IT')
        mk = lambda c, n: Note.objects.create(course=c, chapter_number=n, chapter_title=f'Ch {n}',
                                              price=Decimal('1.000'))
        self.net_notes = [mk(self.net, i) for i in range(1, 6)]
        Note.objects.create(course=self.net, chapter_number=9, chapter_title='Free', price=0)
        self.acc_notes = [mk(self.acc, i) for i in range(1, 4)]
        mk(self.none, 1)
        u = lambda e, n: User.objects.create_user(e, 'pw', name=n)
        self.part = u('part@x.com', 'Mohammed Ali')     # owns 2 of 5 → in
        self.full = u('full@x.com', 'Fatima')           # owns all 5 → out
        self.zero = u('zero@x.com', 'Zainab')           # owns none → out
        self.acc_part = u('acc@x.com', 'Ali')
        for n in self.net_notes[1:3]:
            Access.objects.create(user=self.part, note=n, price=n.price)
        for n in self.net_notes:
            Access.objects.create(user=self.full, note=n, price=n.price)
        Access.objects.create(user=self.acc_part, note=self.acc_notes[0], price=Decimal('1.000'))
        cache.clear()

    def _c(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def _send(self, course, **body):
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as s:
            resp = self._c().post('/api/admin/campaigns/finals/', {'course': course.pk, **body},
                                  format='json')
        self.sent = s.call_args[0][0] if s.call_args else []
        return resp

    def test_courses_are_matched_to_the_exam_sheet_by_code(self):
        from .campaigns import exam_dates
        self.assertEqual(exam_dates('ITNE110 / ITCE101'), (date(2026, 12, 31), date(2026, 12, 31)))
        self.assertEqual(exam_dates('ITIS 103'), (date(2026, 12, 29), date(2026, 12, 29)))
        self.assertEqual(exam_dates('ITCY441 / ITNE350'), (date(2027, 1, 2), date(2027, 1, 2)))
        self.assertIsNone(exam_dates('ITIS10333'))
        self.assertIsNone(exam_dates('E-commerce: Digital Markets'))

    def test_two_codes_with_different_exams_send_before_the_first_and_last_until_the_last(self):
        from .campaigns import exam_dates, exam_schedule
        self.assertEqual(exam_dates('ACC112 / ACA112'), (date(2026, 12, 24), date(2026, 12, 26)))
        row = next(r for r in exam_schedule('finals', date(2026, 12, 21)) if r['course'] == self.acc)
        self.assertEqual(row['send_on'], date(2026, 12, 21))
        resp = self._send(self.acc)
        until = timezone.localtime(Campaign.objects.get().valid_until)
        self.assertEqual((until.date(), until.hour, until.minute), (date(2026, 12, 26), 23, 59))
        self.assertEqual(resp.data['campaign']['valid_until_text'], '26 December')

    def test_the_schedule_says_what_is_due(self):
        from .campaigns import exam_schedule
        rows = {r['course'].name: r for r in exam_schedule('finals', date(2026, 12, 21))}
        self.assertNotIn('E-commerce: Digital Markets', rows)
        self.assertEqual(rows['ACC112 / ACA112']['state'], 'due')
        self.assertEqual(rows['ITNE110 / ITCE101']['state'], 'upcoming')
        self.assertEqual(rows['ITNE110 / ITCE101']['send_on'], date(2026, 12, 28))
        self.assertEqual(rows['ITNE110 / ITCE101']['partial'], 1)
        later = {r['course'].name: r for r in exam_schedule('finals', date(2026, 12, 30))}
        self.assertEqual(later['ACC112 / ACA112']['state'], 'over')
        self.assertEqual(later['ITNE110 / ITCE101']['state'], 'due')

    def test_only_students_with_part_of_the_course_get_it(self):
        resp = self._send(self.net)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual([m['to'] for m in self.sent], ['part@x.com'])
        r = CampaignRecipient.objects.select_related('code').get()
        self.assertEqual(r.detail, '2 of 5')
        self.assertEqual(r.code.percent, 20)
        self.assertTrue(r.code.code.startswith('FINAL-'))

    def test_the_email_names_the_course_and_how_far_they_got(self):
        self._send(self.net)
        m = self.sent[0]
        self.assertEqual(m['subject'], 'Complete your ITNE110 / ITCE101 notes before the exam: 20% off')
        self.assertIn('2 of the 5 chapters', m['html'])
        self.assertIn('until the end of your exam day', m['html'])
        self.assertIn('31 December', m['html'])

    def test_the_campaign_is_tied_to_its_course_and_the_schedule_shows_it_sent(self):
        self._send(self.net)
        c = Campaign.objects.get()
        self.assertEqual((c.kind, c.course), ('finals', self.net))
        data = self._c().get('/api/admin/campaigns/exam-schedule/?kind=finals').data
        row = next(r for r in data['courses'] if r['course_id'] == self.net.pk)
        self.assertEqual(row['state'], 'sent')
        self.assertEqual(row['campaign']['stats']['emailed'], 1)

    def test_two_different_courses_can_be_sent_back_to_back(self):
        self.assertEqual(self._send(self.net).status_code, 201)
        self.assertEqual(self._send(self.acc).status_code, 201)
        self.assertEqual(self._send(self.acc).status_code, 409)   # but not the same one twice

    def test_a_finals_send_needs_a_course_with_an_exam(self):
        self.assertEqual(self._c().post('/api/admin/campaigns/finals/', {}, format='json').status_code, 400)
        self.assertEqual(self._send(self.none).status_code, 400)
        self.assertEqual(Campaign.objects.count(), 0)

    def test_finals_and_midterms_are_boxes_in_the_library(self):
        rows = {t['kind']: t for t in self._c().get('/api/admin/campaigns/templates/').data}
        self.assertTrue(rows['finals']['planner'])
        self.assertTrue(rows['midterms']['planner'])
        self.assertFalse(rows['winback']['planner'])
        self.assertEqual(rows['midterms']['count'], 0)          # no midterm dates yet

    def test_a_campaign_from_an_earlier_period_does_not_count_as_sent(self):
        from .campaigns import exam_schedule
        Campaign.objects.create(kind='finals', course=self.net, percent=20,
                                valid_until=timezone.now(), filters={'period': 'finals-2025-26-s2'})
        Campaign.objects.update(created_at=timezone.now() - timedelta(days=30))
        row = next(r for r in exam_schedule('finals', date(2026, 12, 29)) if r['course'] == self.net)
        self.assertEqual(row['state'], 'due')
        self._send(self.net)
        self.assertTrue(Campaign.objects.filter(course=self.net,
                                                filters__period='finals-2026-27-s1').exists())
        row = next(r for r in exam_schedule('finals', date(2026, 12, 29)) if r['course'] == self.net)
        self.assertEqual(row['state'], 'sent')


class MidtermCampaignTests(TestCase):
    """Midterms work exactly like finals, from their own period of dates."""

    PERIODS = {
        'finals': None,
        'midterms': {'key': 'midterms-test', 'name': 'Midterms · Test', 'percent': 15,
                     'lead_days': 2, 'exams': [{'codes': ['ITNE233'], 'date': '2027-03-10'}]},
    }

    def setUp(self):
        self.admin = User.objects.create_user('admin@x.com', 'pw', name='Admin', role='admin')
        self.course = Course.objects.create(name='ITNE233', college='IT')
        notes = [Note.objects.create(course=self.course, chapter_number=i, chapter_title=f'Ch {i}',
                                     price=Decimal('1.000')) for i in (1, 2, 3)]
        self.part = User.objects.create_user('part@x.com', 'pw', name='Noor')
        Access.objects.create(user=self.part, note=notes[0], price=Decimal('1.000'))
        p = patch('api.campaigns.exam_periods', return_value=self.PERIODS)
        p.start(); self.addCleanup(p.stop)

    def _c(self):
        c = APIClient(); c.force_authenticate(self.admin); return c

    def test_the_plan_uses_the_midterm_dates_and_lead_days(self):
        data = self._c().get('/api/admin/campaigns/exam-schedule/?kind=midterms').data
        self.assertEqual(data['period']['name'], 'Midterms · Test')
        row = data['courses'][0]
        self.assertEqual((row['course'], str(row['send_on']), row['partial']), ('ITNE233', '2027-03-08', 1))

    def test_a_midterm_send_uses_the_period_percent_and_midterm_wording(self):
        with patch('api.emails.send_campaign_batch', side_effect=lambda ms: [''] * len(ms)) as s:
            resp = self._c().post('/api/admin/campaigns/midterms/', {'course': self.course.pk},
                                  format='json')
        self.assertEqual(resp.status_code, 201, resp.data)
        m = s.call_args[0][0][0]
        self.assertEqual(m['subject'], 'Complete your ITNE233 notes before the midterm: 15% off')
        self.assertIn('Your midterm is coming up', m['html'])
        r = CampaignRecipient.objects.select_related('code', 'campaign').get()
        self.assertTrue(r.code.code.startswith('MIDTERM-'))
        self.assertEqual(r.code.percent, 15)
        self.assertEqual(timezone.localtime(r.campaign.valid_until).date(), date(2027, 3, 10))

    def test_no_finals_dates_means_no_finals_sends(self):
        resp = self._c().post('/api/admin/campaigns/finals/', {'course': self.course.pk}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('no final exam dates', resp.data['detail'])
        data = self._c().get('/api/admin/campaigns/exam-schedule/?kind=finals').data
        self.assertIsNone(data['period'])
        self.assertEqual(data['courses'], [])
