import { useEffect, useMemo, useRef, useState } from 'react';
import { Maximize2, Minimize2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../../store/AppContext';
import type { StockPricePoint } from '../../types/api';
import { fmtGregorianDate, fmtNum, toFa } from '../../utils/formatters';
import { PremiumChartGate } from '../ui/Primitives';

export interface ChartMarkerInput {
  time: string;
  position: 'aboveBar' | 'belowBar' | 'inBar';
  color: string;
  shape: 'circle' | 'square' | 'arrowUp' | 'arrowDown';
  text?: string;
}

export interface SimplePoint {
  time: string;
  value: number;
}

export function MarketChart({
  data = [],
  ohlc,
  type = 'area',
  height = 280,
  color = '#3b82f6',
  unitLabel = '٪',
  markers = [],
  allowFullscreen = true,
  onHoverTime,
}: {
  data?: SimplePoint[];
  ohlc?: StockPricePoint[];
  type?: 'area' | 'line' | 'candlestick';
  height?: number;
  color?: string;
  unitLabel?: string;
  markers?: ChartMarkerInput[];
  allowFullscreen?: boolean;
  onHoverTime?: (time: string | null) => void;
}) {
  const { theme, dateMode, chartAllowed } = useApp();
  const navigate = useNavigate();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const onHoverRef = useRef(onHoverTime);
  onHoverRef.current = onHoverTime;

  const [fullscreen, setFullscreen] = useState(false);
  const [chartError, setChartError] = useState('');

  const seriesSignature = useMemo(() => {
    const len = ohlc ? ohlc.length : data.length;
    const first = ohlc ? ohlc[0]?.time : data[0]?.time;
    const last = ohlc ? ohlc[ohlc.length - 1]?.time : data[data.length - 1]?.time;
    return `${type}:${len}:${first || ''}:${last || ''}:${markers.length}:${theme}:${dateMode}:${color}`;
  }, [ohlc, data, type, markers.length, theme, dateMode, color]);

  useEffect(() => {
    if (!chartAllowed || !containerRef.current) return;
    const el = containerRef.current;
    let disposed = false;
    let resizeObserver: ResizeObserver | null = null;
    let chartInstance: { remove: () => void; resize: (w: number, h: number) => void } | null = null;

    async function mountChart() {
      try {
        const lc = await import('lightweight-charts');
        if (disposed || !el) return;

        const isDark = theme === 'dark';
        const bgColor = isDark ? '#101724' : '#ffffff';
        const textColor = isDark ? '#94a3b8' : '#475569';
        const gridColor = isDark ? 'rgba(31, 43, 63, 0.7)' : 'rgba(220, 227, 236, 0.8)';

        const chart = lc.createChart(el, {
          width: el.clientWidth || 600,
          height: fullscreen ? Math.max(380, window.innerHeight - 140) : height,
          layout: {
            background: { color: bgColor },
            textColor,
            fontFamily: 'Vazirmatn, Tahoma, sans-serif',
            fontSize: 11,
          },
          grid: {
            vertLines: { color: gridColor },
            horzLines: { color: gridColor },
          },
          rightPriceScale: {
            borderColor: isDark ? '#1f2b3f' : '#dce3ec',
          },
          timeScale: {
            borderColor: isDark ? '#1f2b3f' : '#dce3ec',
            rightOffset: 2,
            tickMarkFormatter: (time: unknown) => {
              if (typeof time === 'string') {
                return fmtGregorianDate(time, dateMode);
              }
              return String(time ?? '');
            },
          },
          localization: {
            timeFormatter: (time: unknown) => {
              if (typeof time === 'string') return fmtGregorianDate(time, dateMode);
              return String(time ?? '');
            },
            priceFormatter: (price: number) => `${fmtNum(price, Math.abs(price) < 100 ? 2 : 0)} ${unitLabel}`,
          },
          crosshair: {
            mode: lc.CrosshairMode.Normal,
          },
        });

        chartInstance = chart;

        if (type === 'candlestick' && ohlc && ohlc.length > 0) {
          const candleSeries = chart.addSeries(lc.CandlestickSeries, {
            upColor: isDark ? '#10b981' : '#059669',
            downColor: isDark ? '#ef4444' : '#dc2626',
            borderUpColor: isDark ? '#10b981' : '#059669',
            borderDownColor: isDark ? '#ef4444' : '#dc2626',
            wickUpColor: isDark ? '#10b981' : '#059669',
            wickDownColor: isDark ? '#ef4444' : '#dc2626',
          });
          candleSeries.setData(
            ohlc.map((p) => ({
              time: p.time,
              open: p.open,
              high: p.high,
              low: p.low,
              close: p.close,
            })),
          );

          const hasVolume = ohlc.some((p) => p.volume !== null && p.volume > 0);
          if (hasVolume) {
            const volSeries = chart.addSeries(lc.HistogramSeries, {
              priceFormat: { type: 'volume' },
              priceScaleId: '',
            });
            volSeries.priceScale().applyOptions({
              scaleMargins: { top: 0.8, bottom: 0 },
            });
            volSeries.setData(
              ohlc.map((p) => ({
                time: p.time,
                value: p.volume || 0,
                color:
                  p.close >= p.open
                    ? isDark
                      ? 'rgba(16, 185, 129, 0.25)'
                      : 'rgba(5, 150, 105, 0.22)'
                    : isDark
                      ? 'rgba(239, 68, 68, 0.25)'
                      : 'rgba(220, 38, 38, 0.22)',
              })),
            );
          }

          if (markers.length > 0) {
            lc.createSeriesMarkers(candleSeries, markers);
          }
        } else if (type === 'line') {
          const lineSeries = chart.addSeries(lc.LineSeries, {
            color,
            lineWidth: 2,
          });
          lineSeries.setData(data.map((d) => ({ time: d.time, value: d.value })));
          if (markers.length > 0) {
            lc.createSeriesMarkers(lineSeries, markers);
          }
        } else {
          const areaSeries = chart.addSeries(lc.AreaSeries, {
            lineColor: color,
            topColor: `${color}38`,
            bottomColor: `${color}05`,
            lineWidth: 2,
          });
          areaSeries.setData(data.map((d) => ({ time: d.time, value: d.value })));
          if (markers.length > 0) {
            lc.createSeriesMarkers(areaSeries, markers);
          }
        }

        chart.timeScale().fitContent();

        chart.subscribeCrosshairMove((param) => {
          if (!onHoverRef.current) return;
          if (!param.time) {
            onHoverRef.current(null);
          } else if (typeof param.time === 'string') {
            onHoverRef.current(param.time);
          }
        });

        resizeObserver = new ResizeObserver(() => {
          if (!el || !chartInstance) return;
          chartInstance.resize(
            el.clientWidth || 600,
            fullscreen ? Math.max(380, window.innerHeight - 140) : height,
          );
        });
        resizeObserver.observe(el);
        setChartError('');
      } catch (err) {
        if (!disposed) {
          setChartError(err instanceof Error ? err.message : 'خطا در رسم نمودار');
        }
      }
    }

    void mountChart();

    return () => {
      disposed = true;
      resizeObserver?.disconnect();
      chartInstance?.remove();
    };
  }, [chartAllowed, seriesSignature, height, fullscreen]);

  if (!chartAllowed) {
    return <PremiumChartGate onUpgrade={() => navigate('/account')} />;
  }

  const hasPoints = type === 'candlestick' ? Boolean(ohlc && ohlc.length > 0) : data.length > 0;

  return (
    <div
      className={
        fullscreen
          ? 'fixed inset-0 z-50 bg-[var(--bg-surface)] p-4 flex flex-col gap-3'
          : 'relative w-full'
      }
    >
      {allowFullscreen && hasPoints && (
        <div className="flex items-center justify-between gap-2 mb-1.5">
          <span className="text-[11px] text-[var(--text-muted)]">
            تعداد نقاط: <span className="num">{toFa(ohlc ? ohlc.length : data.length)}</span>
          </span>
          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            aria-label={fullscreen ? 'خروج از حالت تمام‌صفحه' : 'نمایش تمام‌صفحه نمودار'}
            className="inline-flex items-center gap-1 px-2 py-1 text-[11px] rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            {fullscreen ? (
              <>
                <Minimize2 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>بستن</span>
              </>
            ) : (
              <>
                <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>تمام‌صفحه</span>
              </>
            )}
          </button>
        </div>
      )}

      {chartError && (
        <div className="p-3 rounded border border-[var(--down)]/40 text-xs text-[var(--down)]">
          {chartError}
        </div>
      )}

      {!hasPoints ? (
        <div
          style={{ height }}
          className="flex items-center justify-center rounded border border-dashed border-[var(--border-hairline)] text-xs text-[var(--text-muted)]"
        >
          دادهٔ نمودار برای این نما موجود نیست
        </div>
      ) : (
        <div
          ref={containerRef}
          data-testid="market-chart-canvas"
          style={{ height: fullscreen ? '100%' : height }}
          className="w-full overflow-hidden rounded border border-[var(--border-hairline)]"
        />
      )}
    </div>
  );
}
