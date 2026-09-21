from django.urls import path

from registration import views

urlpatterns = [
    path('proof/<int:pk>/<int:index>', views.proof_file, name='proof_file'),
]
