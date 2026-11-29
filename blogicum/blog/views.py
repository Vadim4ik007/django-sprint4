from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.generic import (
    CreateView, DeleteView, DetailView, ListView, UpdateView
)

from .forms import CommentForm, PostForm, UserProfileForm
from .models import Category, Comment, Post

User = get_user_model()

POSTS_PER_PAGE = 10


def get_posts(queryset=None, published_only=True):
    """Вернуть посты с подгруженными связями и числом комментариев.

    published_only=True оставляет только то, что видно всем посетителям:
    опубликованные посты с датой не позже текущей в опубликованной категории.
    """
    if queryset is None:
        queryset = Post.objects.all()
    queryset = queryset.select_related(
        'category', 'location', 'author'
    ).annotate(
        comment_count=Count('comments')
    ).order_by('-pub_date')
    if published_only:
        queryset = queryset.filter(
            is_published=True,
            pub_date__lte=timezone.now(),
            category__is_published=True,
        )
    return queryset


class PostListView(ListView):
    """Главная страница: лента публикаций."""

    template_name = 'blog/index.html'
    paginate_by = POSTS_PER_PAGE

    def get_queryset(self):
        return get_posts()


class CategoryPostListView(ListView):
    """Публикации выбранной категории."""

    template_name = 'blog/category.html'
    paginate_by = POSTS_PER_PAGE

    def get_category(self):
        if not hasattr(self, '_category'):
            self._category = get_object_or_404(
                Category,
                slug=self.kwargs['category_slug'],
                is_published=True,
            )
        return self._category

    def get_queryset(self):
        return get_posts(Post.objects.filter(category=self.get_category()))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['category'] = self.get_category()
        return context


class ProfileView(ListView):
    """Страница пользователя и его публикации."""

    template_name = 'blog/profile.html'
    paginate_by = POSTS_PER_PAGE

    def get_profile(self):
        if not hasattr(self, '_profile'):
            self._profile = get_object_or_404(
                User, username=self.kwargs['username']
            )
        return self._profile

    def get_queryset(self):
        profile = self.get_profile()
        # Хозяин страницы видит все свои посты, остальные — только
        # опубликованные.
        return get_posts(
            profile.posts.all(),
            published_only=self.request.user != profile,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['profile'] = self.get_profile()
        return context


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    """Редактирование данных текущего пользователя."""

    form_class = UserProfileForm
    template_name = 'blog/user.html'

    def get_object(self, queryset=None):
        return self.request.user

    def get_success_url(self):
        return reverse('blog:profile', args=(self.request.user.username,))


class PostDetailView(DetailView):
    """Страница публикации с комментариями."""

    model = Post
    template_name = 'blog/detail.html'
    pk_url_kwarg = 'post_id'

    def get_object(self, queryset=None):
        post = get_object_or_404(Post, id=self.kwargs['post_id'])
        if post.author != self.request.user:
            # Чужие скрытые и отложенные посты недоступны.
            post = get_object_or_404(get_posts(), id=self.kwargs['post_id'])
        return post

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = CommentForm()
        context['comments'] = self.object.comments.select_related('author')
        return context


class PostMixin:
    model = Post
    pk_url_kwarg = 'post_id'
    template_name = 'blog/create.html'


class PostAuthorMixin(PostMixin):
    """Не-автора (включая анонима) отправляет на страницу публикации."""

    def dispatch(self, request, *args, **kwargs):
        post = get_object_or_404(Post, id=kwargs['post_id'])
        if post.author != request.user:
            return redirect('blog:post_detail', post_id=post.id)
        return super().dispatch(request, *args, **kwargs)


class PostCreateView(LoginRequiredMixin, PostMixin, CreateView):
    form_class = PostForm

    def form_valid(self, form):
        form.instance.author = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('blog:profile', args=(self.request.user.username,))


class PostUpdateView(PostAuthorMixin, UpdateView):
    form_class = PostForm

    def get_success_url(self):
        return reverse('blog:post_detail', args=(self.object.id,))


class PostDeleteView(PostAuthorMixin, DeleteView):

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Шаблон create.html показывает удаляемый пост через form.instance.
        context['form'] = PostForm(instance=self.object)
        return context

    def get_success_url(self):
        return reverse('blog:profile', args=(self.request.user.username,))


class CommentCreateView(LoginRequiredMixin, CreateView):
    model = Comment
    form_class = CommentForm
    template_name = 'blog/comment.html'

    def dispatch(self, request, *args, **kwargs):
        self.post_obj = get_object_or_404(
            get_posts(published_only=False), id=kwargs['post_id']
        )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        # Форма комментария живёт на странице публикации.
        return redirect('blog:post_detail', post_id=self.post_obj.id)

    def form_valid(self, form):
        form.instance.author = self.request.user
        form.instance.post = self.post_obj
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('blog:post_detail', args=(self.post_obj.id,))


class CommentAuthorMixin(LoginRequiredMixin):
    model = Comment
    pk_url_kwarg = 'comment_id'
    template_name = 'blog/comment.html'

    def get_queryset(self):
        return Comment.objects.filter(post_id=self.kwargs['post_id'])

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            comment = get_object_or_404(
                self.get_queryset(), id=kwargs['comment_id']
            )
            if comment.author != request.user:
                return redirect('blog:post_detail', post_id=kwargs['post_id'])
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse('blog:post_detail', args=(self.kwargs['post_id'],))


class CommentUpdateView(CommentAuthorMixin, UpdateView):
    form_class = CommentForm


class CommentDeleteView(CommentAuthorMixin, DeleteView):
    pass
