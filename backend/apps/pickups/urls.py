from django.urls import path

from . import views

urlpatterns = [
    path("admin/tag-rolls", views.AdminTagRollList.as_view()),
    path("admin/tag-rolls/<int:pk>", views.AdminTagRollDetail.as_view()),
    path("admin/tag-rolls/<int:pk>/codes", views.AdminTagRollCodes.as_view()),
    path("admin/tag-rolls/<int:pk>/receive", views.AdminTagRollReceive.as_view()),
    path("admin/tag-rolls/<int:pk>/issue", views.AdminTagRollIssue.as_view()),
    path("admin/tag-rolls/<int:pk>/return", views.AdminTagRollReturn.as_view()),
    path("admin/tag-rolls/<int:pk>/void", views.AdminTagRollVoid.as_view()),
    path("admin/tags/<str:code>", views.AdminTagDetail.as_view()),
    path("admin/tags/<str:code>/void", views.AdminTagVoid.as_view()),
]
