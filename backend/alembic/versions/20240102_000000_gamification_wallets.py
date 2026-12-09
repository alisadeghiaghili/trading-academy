"""Gamification tables, wallet and remaining models.

The initial migration only created the core nine tables; every gamification
table (badges, XP, challenges, tutorials, pattern games, economic calendar,
news) and the paper-trading wallet were previously created only as a side
effect of ``Base.metadata.create_all`` at app startup. This migration makes
``alembic upgrade head`` produce the complete schema.

Revision ID: 20240102_000000_gamification_wallets
Revises: 20240101_000000_initial
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '20240102_000000_gamification_wallets'
down_revision = '20240101_000000_initial'
branch_labels = None
depends_on = None

achievement_category = sa.Enum(
    'learning', 'trading', 'quiz', 'streak', 'risk', 'social', 'exploration',
    'mastery', name='achievementcategory', native_enum=False,
)
badge_tier = sa.Enum(
    'bronze', 'silver', 'gold', 'platinum', 'diamond',
    name='badgetier', native_enum=False,
)
user_level = sa.Enum(
    'beginner', 'novice', 'intermediate', 'advanced', 'expert', 'master',
    'grandmaster', 'legend', name='userlevel', native_enum=False,
)
challenge_type = sa.Enum(
    'daily_lesson', 'daily_quiz', 'daily_trade', 'daily_login',
    'weekly_challenge', 'special_event', 'pattern_spotter', 'risk_manager',
    'strategy_master', 'news_tracker', name='challengetype', native_enum=False,
)


def upgrade() -> None:
    # Wallets (paper trading)
    op.create_table(
        'wallets',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('balance', sa.Float(), nullable=False, server_default='10000'),
        sa.Column('starting_balance', sa.Float(), nullable=False, server_default='10000'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
    )
    op.create_index('ix_wallets_user', 'wallets', ['user_id'])

    # Badges
    op.create_table(
        'badges',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('code', sa.String(100), nullable=False),
        sa.Column('name', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('description', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('category', achievement_category, nullable=False),
        sa.Column('tier', badge_tier, nullable=False, server_default='bronze'),
        sa.Column('icon_url', sa.String(500), nullable=True),
        sa.Column('icon_emoji', sa.String(10), nullable=False, server_default='🏅'),
        sa.Column('xp_reward', sa.Integer(), nullable=False, server_default='50'),
        sa.Column('criteria', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('is_secret', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    op.create_index('ix_badges_code', 'badges', ['code'])

    op.create_table(
        'user_badges',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('badge_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('earned_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['badge_id'], ['badges.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_user_badges_user', 'user_badges', ['user_id'])
    op.create_index('ix_user_badges_badge', 'user_badges', ['badge_id'])

    # XP tracking
    op.create_table(
        'user_xp',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('total_xp', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('current_level', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('level_title', user_level, nullable=False, server_default='beginner'),
        sa.Column('xp_to_next_level', sa.Integer(), nullable=False, server_default='100'),
        sa.Column('lessons_completed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('quizzes_passed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('trades_completed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('login_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('longest_login_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('learning_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('longest_learning_streak', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('perfect_quizzes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_study_time_minutes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
    )
    op.create_index('ix_user_xp_user', 'user_xp', ['user_id'])

    op.create_table(
        'xp_transactions',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('amount', sa.Integer(), nullable=False),
        sa.Column('source', sa.String(50), nullable=False),
        sa.Column('source_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('description', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_xp_transactions_user', 'xp_transactions', ['user_id'])

    # Challenges
    op.create_table(
        'daily_challenges',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('challenge_type', challenge_type, nullable=False),
        sa.Column('title', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('description', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('target', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('xp_reward', sa.Integer(), nullable=False, server_default='100'),
        sa.Column('coin_reward', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('bonus_xp', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('start_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'user_challenges',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('challenge_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('progress', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_completed', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('xp_earned', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['challenge_id'], ['daily_challenges.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_user_challenges_user', 'user_challenges', ['user_id'])
    op.create_index('ix_user_challenges_challenge', 'user_challenges', ['challenge_id'])

    # Daily login rewards
    op.create_table(
        'daily_rewards',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reward_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('streak_day', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('xp_earned', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('coin_earned', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('bonus_claimed', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_daily_rewards_user', 'daily_rewards', ['user_id'])

    # Leaderboards
    op.create_table(
        'leaderboard_entries',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('category', sa.String(50), nullable=False),
        sa.Column('score', sa.Float(), nullable=False, server_default='0'),
        sa.Column('rank', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('period', sa.String(20), nullable=False),
        sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_leaderboard_entries_user', 'leaderboard_entries', ['user_id'])

    # Tutorials
    op.create_table(
        'tutorials',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('slug', sa.String(100), nullable=False),
        sa.Column('title', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('description', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('category', sa.String(50), nullable=False),
        sa.Column('difficulty', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('steps', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('estimated_minutes', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('xp_reward', sa.Integer(), nullable=False, server_default='50'),
        sa.Column('required_tier', sa.String(20), nullable=False, server_default='free'),
        sa.Column('is_published', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug'),
    )
    op.create_index('ix_tutorials_slug', 'tutorials', ['slug'])

    op.create_table(
        'user_tutorials',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('tutorial_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('current_step', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_completed', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('time_spent_seconds', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tutorial_id'], ['tutorials.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_user_tutorials_user', 'user_tutorials', ['user_id'])
    op.create_index('ix_user_tutorials_tutorial', 'user_tutorials', ['tutorial_id'])

    # Pattern recognition games
    op.create_table(
        'pattern_games',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('slug', sa.String(100), nullable=False),
        sa.Column('title', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('description', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('difficulty', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('pattern_type', sa.String(50), nullable=False),
        sa.Column('chart_data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('correct_answer', sa.String(50), nullable=False),
        sa.Column('options', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('explanation', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('xp_reward', sa.Integer(), nullable=False, server_default='30'),
        sa.Column('is_published', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug'),
    )
    op.create_index('ix_pattern_games_slug', 'pattern_games', ['slug'])

    op.create_table(
        'pattern_game_attempts',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('game_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_answer', sa.String(50), nullable=False),
        sa.Column('is_correct', sa.Boolean(), nullable=False),
        sa.Column('time_taken_seconds', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('xp_earned', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('attempted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['game_id'], ['pattern_games.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pattern_game_attempts_user', 'pattern_game_attempts', ['user_id'])
    op.create_index('ix_pattern_game_attempts_game', 'pattern_game_attempts', ['game_id'])

    # Economic calendar
    op.create_table(
        'economic_events',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('title_fa', sa.String(255), nullable=True),
        sa.Column('title_de', sa.String(255), nullable=True),
        sa.Column('country', sa.String(10), nullable=False),
        sa.Column('impact', sa.String(20), nullable=False),
        sa.Column('event_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('actual_value', sa.String(50), nullable=True),
        sa.Column('forecast_value', sa.String(50), nullable=True),
        sa.Column('previous_value', sa.String(50), nullable=True),
        sa.Column('currency', sa.String(10), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_published', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )

    # News feed
    op.create_table(
        'news_items',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('title', sa.String(500), nullable=False),
        sa.Column('title_fa', sa.String(500), nullable=True),
        sa.Column('title_de', sa.String(500), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('summary_fa', sa.Text(), nullable=True),
        sa.Column('summary_de', sa.Text(), nullable=True),
        sa.Column('content_url', sa.String(500), nullable=True),
        sa.Column('source', sa.String(100), nullable=False),
        sa.Column('source_url', sa.String(500), nullable=True),
        sa.Column('image_url', sa.String(500), nullable=True),
        sa.Column('category', sa.String(50), nullable=False),
        sa.Column('sentiment', sa.String(20), nullable=True),
        sa.Column('related_symbols', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('importance', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('is_published', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_news_items_published', 'news_items', ['published_at'])


def downgrade() -> None:
    op.drop_table('news_items')
    op.drop_table('economic_events')
    op.drop_table('pattern_game_attempts')
    op.drop_table('pattern_games')
    op.drop_table('user_tutorials')
    op.drop_table('tutorials')
    op.drop_table('leaderboard_entries')
    op.drop_table('daily_rewards')
    op.drop_table('user_challenges')
    op.drop_table('daily_challenges')
    op.drop_table('xp_transactions')
    op.drop_table('user_xp')
    op.drop_table('user_badges')
    op.drop_table('badges')
    op.drop_table('wallets')