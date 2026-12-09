import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "@/services/api";
import { LoadingSpinner, ErrorMessage } from "@/components/common";
import { TradingChart } from "@/components/charts/TradingChart";
import { cn, extractApiError } from "@/utils";

const TIMEFRAMES = ["1h", "4h", "1d", "1w"] as const;
const SYMBOLS = [
  { symbol: "BTC/USDT", name: "Bitcoin" },
  { symbol: "ETH/USDT", name: "Ethereum" },
  { symbol: "SOL/USDT", name: "Solana" },
];

/**
 * Honest analytics view: real OHLCV market data via GET /market-data/ohlcv.
 * Indicator/pattern cards and the patterns/fundamental/sentiment tabs were
 * removed — no backend endpoints exist for them and the old content was
 * hardcoded fake data.
 */
export function AnalyticsPage() {
  const { t } = useTranslation();
  const [selectedSymbol, setSelectedSymbol] = useState("BTC/USDT");
  const [timeframe, setTimeframe] = useState<string>("1d");
  const [chartData, setChartData] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const loadData = async () => {
      setIsLoading(true);
      try {
        const ohlcvData = await api.getOHLCV({
          symbol: selectedSymbol,
          timeframe,
          limit: 200,
        });
        setChartData(ohlcvData.items || []);
      } catch (err: any) {
        setError(extractApiError(err));
      } finally {
        setIsLoading(false);
      }
    };
    loadData();
  }, [selectedSymbol, timeframe]);

  if (isLoading) return <LoadingSpinner size="lg" label={t("app.loading")} />;
  if (error) return <ErrorMessage message={error} onRetry={() => window.location.reload()} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-surface-900 dark:text-surface-50">{t("analytics.title")}</h1>
        <p className="text-surface-600 dark:text-surface-400">{t("app.tagline")}</p>
      </div>

      {/* Controls */}
      <div className="card p-4">
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex items-center gap-2">
            {SYMBOLS.map((s) => (
              <button
                key={s.symbol}
                onClick={() => setSelectedSymbol(s.symbol)}
                className={cn(
                  "px-3 py-1.5 rounded-lg text-sm font-medium transition-colors",
                  selectedSymbol === s.symbol
                    ? "bg-primary-600 text-white"
                    : "bg-surface-100 dark:bg-surface-700 text-surface-700 dark:text-surface-300 hover:bg-surface-200"
                )}
              >
                {s.symbol}
              </button>
            ))}
          </div>
          <div className="w-px h-6 bg-surface-200 dark:bg-surface-700" />
          <div className="flex items-center gap-2">
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                onClick={() => setTimeframe(tf)}
                className={cn(
                  "px-3 py-1.5 rounded-lg text-sm font-medium transition-colors",
                  timeframe === tf
                    ? "bg-primary-600 text-white"
                    : "bg-surface-100 dark:bg-surface-700 text-surface-700 dark:text-surface-300 hover:bg-surface-200"
                )}
              >
                {tf}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Real market chart */}
      <div className="card p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold text-surface-900 dark:text-surface-50">{selectedSymbol}</h2>
          <span className="text-sm text-surface-500">{timeframe}</span>
        </div>
        <TradingChart data={chartData} height={500} showVolume />
      </div>
    </div>
  );
}