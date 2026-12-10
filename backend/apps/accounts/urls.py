from django.urls import path

from . import rider_views, views

urlpatterns = [
    path("auth/sign-in", views.SignInView.as_view()),
    path("auth/refresh", views.RefreshView.as_view()),
    path("auth/logout", views.LogoutView.as_view()),
    path("auth/password-reset", views.PasswordResetRequestView.as_view()),
    path("auth/password-reset/confirm", views.PasswordResetConfirmView.as_view()),
    path("auth/two-factor/setup", views.TwoFactorSetupView.as_view()),
    path("auth/two-factor/setup/confirm", views.TwoFactorSetupConfirmView.as_view()),
    path("auth/two-factor/verify", views.TwoFactorVerifyView.as_view()),
    path("auth/invites/lookup", views.InviteLookupView.as_view()),
    path("auth/invites/accept", views.InviteAcceptView.as_view()),
    path("me", views.MeView.as_view()),
    path("admin/invites", views.AdminInviteListView.as_view()),
    path("admin/invites/<int:invite_id>", views.AdminInviteDetailView.as_view()),
    path("auth/rider-sign-up", rider_views.RiderSignUpView.as_view()),
    path("rider/application", rider_views.OwnApplicationView.as_view()),
    path("admin/rider-applications", rider_views.AdminApplicationList.as_view()),
    path("admin/rider-applications/<int:pk>", rider_views.AdminApplicationDetail.as_view()),
    path(
        "admin/rider-applications/<int:pk>/approve",
        rider_views.AdminApplicationApprove.as_view(),
    ),
    path("admin/rider-applications/<int:pk>/reject", rider_views.AdminApplicationReject.as_view()),
]
