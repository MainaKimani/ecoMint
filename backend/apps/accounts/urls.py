from django.urls import path

from . import views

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
]
