import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Brain, MessageSquare } from "lucide-react";
import { api } from "@/services/api";
import { LoadingSpinner, ErrorMessage } from "@/components/common";
import { cn, formatCurrency, formatPercent, extractApiError } from "@/utils";

/**
 * Coaching page — honest state.
 *
 * The backend `/coaching/*` endpoints do not exist yet, so there is no
 * AI coaching analysis to show. This page displays only REAL trade
 * statistics (GET /trades/stats/summary) plus an explicit empty state.
 * The previous hardcoded feedback, "Strengths: grade B / 75%", fake
 * recommendations and the non-functional Analyze button were removed.
 */
export function CoachingPage() {
  const { t } = useTranslation();
  const [stats, setStats] = useState<any>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const loadStats = async () => {
      setIsLoading(true);
      try {
        const statsData = await api.getTradeStats();
        setStats(statsData);
      } catch (err: any) {
        setError(extractApiError(err));
      } finally {
        setIsLoading(false);
      }
    };
    loadStats();
  }, []);

  if (isLoading) return <LoadingSpinner size="lg" label={t("app.loading")} />;
  if (error) return <ErrorMessage message={error} onRetry={() => window.location.reload()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-surface-900 dark:text-surface-50">{t("coaching.title")}</h1>
        <p className="text-surface-600 dark:text-surface-400">{t("app.tagline")}</p>
      </div>

      {/* Real trading statistics */}
      <div className="card p-6 space-y-6">
        <h2 className="text-lg font-semibold text-surface-900 dark:text-surface-50 flex items-center gap-2">
          <Brain className="h-5 w-5 text-primary-600" />
          {t("coaching.pattern")}
        </h2>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <div className="card p-4 text-center">
            <p className="text-sm text-surface-500">{t("portfolio.win_rate")}</p>
            <p className={cn("text-2xl font-bold", (stats?.winRate || 0) >= 50 ? "text-green-600" : "text-red-600")}>
              {formatPercent(stats?.winRate || 0)}
            </p>
          </div>
          <div className="card p-4 text-center">
            <p className="text-sm text-surface-500">{t("app.total_trades")}</p>
            <p className="text-2xl font-bold text-surface-900 dark:text-surface-50">
              {stats?.totalTrades || 0}
            </p>
          </div>
          <div className="card p-4 text-center">
            <p className="text-sm text-surface-500">{t("trading.pnl")}</p>
            <p className={cn("text-2xl font-bold", (stats?.totalPnl || 0) >= 0 ? "text-green-600" : "text-red-600")}>
              {formatCurrency(stats?.totalPnl || 0)}
            </p>
          </div>
          <div className="card p-4 text-center">
            <p className="text-sm text-surface-500">{t("portfolio.best_trade")}</p>
            <p className="text-2xl font-bold text-green-600">{formatCurrency(stats?.bestTrade || 0)}</p>
          </div>
        </div>
      </div>

      {/* Honest empty state — no fake analysis */}
      <div className="card p-12 text-center">
        <MessageSquare className="h-12 w-12 text-surface-300 dark:text-surface-600 mx-auto mb-4" />
        <p className="text-surface-600 dark:text-surface-400 max-w-md mx-auto">{t("coaching.empty")}</p>
      </div>
    </div>
  );
}