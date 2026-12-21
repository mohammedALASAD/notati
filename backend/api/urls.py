from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView
from . import views

urlpatterns = [
    # Health check (no DB query — used by UptimeRobot to keep Render awake)
    path('health/', views.health, name='health'),

    # Auth
    path('auth/register/',         views.RegisterView.as_view(),        name='register'),
    path('auth/verify/',           views.VerifyEmailView.as_view(),     name='verify'),
    path('auth/resend/',           views.ResendCodeView.as_view(),      name='resend'),
    path('auth/password/forgot/',  views.PasswordForgotView.as_view(),  name='password-forgot'),
    path('auth/password/reset/',   views.PasswordResetView.as_view(),   name='password-reset'),
    path('auth/login/',            views.ThrottledLoginView.as_view(),  name='login'),
    path('auth/token/refresh/',    TokenRefreshView.as_view(),          name='token-refresh'),
    path('auth/me/',               views.MeView.as_view(),              name='me'),

    # Courses
    path('courses/',            views.CourseListCreateView.as_view(), name='course-list'),
    path('courses/<int:pk>/',   views.CourseDetailView.as_view(),     name='course-detail'),

    # Notes
    path('notes/',              views.NoteListCreateView.as_view(),   name='note-list'),
    path('notes/<int:pk>/',     views.NoteDetailView.as_view(),       name='note-detail'),
    path('notes/<int:pk>/download/', views.NoteDownloadView.as_view(), name='note-download'),
    path('notes/<int:pk>/sample/',   views.NoteSampleView.as_view(),   name='note-sample'),
    path('notes/<int:pk>/notify-update/', views.NoteNotifyUpdateView.as_view(), name='note-notify-update'),

    # Note files
    path('note-files/',                     views.NoteFileListCreateView.as_view(),  name='note-file-list'),
    path('note-files/<int:pk>/',            views.NoteFileDetailView.as_view(),      name='note-file-detail'),
    path('note-files/<int:pk>/download/',   views.NoteFileDownloadView.as_view(),    name='note-file-download'),
    path('note-files/<int:pk>/sample/',     views.NoteFileSampleView.as_view(),      name='note-file-sample'),

    # Upload files
    path('upload-files/',                   views.UploadFileListCreateView.as_view(),  name='upload-file-list'),
    path('upload-files/<int:pk>/',          views.UploadFileDetailView.as_view(),      name='upload-file-detail'),
    path('upload-files/<int:pk>/download/', views.UploadFileDownloadView.as_view(),    name='upload-file-download'),

    # Access
    path('access/',             views.AccessListCreateView.as_view(), name='access-list'),
    path('access/<int:pk>/',    views.AccessDetailView.as_view(),     name='access-detail'),

    # Uploads
    path('uploads/',                        views.UploadListCreateView.as_view(),  name='upload-list'),
    path('uploads/<int:pk>/',               views.UploadDetailView.as_view(),      name='upload-detail'),
    path('uploads/<int:pk>/download/',      views.UploadDownloadView.as_view(),    name='upload-download'),

    # Admin
    path('admin/users/',        views.AdminUserListView.as_view(),    name='admin-users'),
    path('admin/users/<int:pk>/', views.AdminUserDetailView.as_view(), name='admin-user-detail'),
    path('admin/users/<int:pk>/profile/', views.AdminUserProfileView.as_view(), name='admin-user-profile'),
    path('admin/stats/',             views.admin_stats,             name='admin-stats'),
    path('admin/sales/',            views.admin_sales,             name='admin-sales'),
    path('admin/note-views/',       views.admin_note_views,        name='admin-note-views'),
    path('admin/trace/',            views.admin_trace,             name='admin-trace'),
    path('admin/sales-workbook/',   views.SalesWorkbookView.as_view(),  name='admin-sales-workbook'),
    path('admin/semesters/',        views.SemesterListView.as_view(),   name='admin-semesters'),
    path('admin/semesters/<int:pk>/', views.SemesterDetailView.as_view(), name='admin-semester-detail'),

    # Bag
    path('bag/',       views.BagView.as_view(),      name='bag'),
    path('bag/clear/', views.BagClearView.as_view(), name='bag-clear'),

    # Orders
    path('orders/',                   views.OrderListCreateView.as_view(), name='order-list'),
    path('admin/orders/',             views.AdminOrderListView.as_view(),  name='admin-order-list'),
    path('admin/orders/<int:pk>/',    views.AdminOrderDetailView.as_view(), name='admin-order-detail'),
    path('discount/validate/',        views.DiscountValidateView.as_view(),        name='discount-validate'),
    path('admin/discounts/',          views.AdminDiscountListCreateView.as_view(), name='admin-discount-list'),
    path('admin/discounts/<int:pk>/', views.AdminDiscountDetailView.as_view(),     name='admin-discount-detail'),

    # Testimonials
    path('testimonials/',              views.TestimonialPublicView.as_view(),       name='testimonial-list'),
    path('testimonials/submit/',       views.TestimonialCreateView.as_view(),       name='testimonial-submit'),
    path('testimonials/prompt/',       views.ReviewPromptView.as_view(),            name='testimonial-prompt'),
    path('admin/testimonials/',        views.TestimonialAdminListView.as_view(),    name='admin-testimonial-list'),
    path('admin/testimonials/<int:pk>/', views.TestimonialAdminDetailView.as_view(), name='admin-testimonial-detail'),
    path('admin/send-email/',            views.AdminSendEmailView.as_view(),          name='admin-send-email'),
    path('admin/broadcast-email/',       views.AdminBroadcastEmailView.as_view(),     name='admin-broadcast-email'),
    path('admin/campaigns/',             views.AdminCampaignListView.as_view(),       name='admin-campaigns'),
    path('admin/campaigns/finals-schedule/', views.AdminFinalsScheduleView.as_view(), name='admin-finals-schedule'),
    path('admin/campaigns/templates/',   views.AdminCampaignTemplatesView.as_view(),  name='admin-campaign-templates'),
    path('admin/campaigns/<int:pk>/send/', views.AdminCampaignSendView.as_view(),     name='admin-campaign-send'),
    path('admin/campaigns/<str:kind>/',  views.AdminCampaignKindView.as_view(),       name='admin-campaign-kind'),
    path('unsubscribe/',                 views.UnsubscribeView.as_view(),             name='unsubscribe'),
]
