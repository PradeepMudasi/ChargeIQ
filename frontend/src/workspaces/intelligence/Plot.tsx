import { useEffect, useId, useRef, useState, type PointerEvent } from 'react';
import { useReducedMotion } from '../../scenes/motion';
import { numberLabel } from './data';

export type ChartProps = {
  label: string;
  unit: string;
  labels: string[];
  axisLabels?: string[];
  series: { name: string; color: string; values: (number | null)[] }[];
  kind?: 'line' | 'bar';
  times?: number[];
  gap?: number;
  zoom?: boolean;
};

const edge = { left: 53, top: 13, bottom: 36, right: 15 };

export default function Plot({ label, unit, labels, axisLabels, series, kind = 'line', times, gap, zoom }: ChartProps) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const description = useId();
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [hidden, setHidden] = useState<string[]>([]);
  const [position, setPosition] = useState<number | null>(null);
  const [extent, setExtent] = useState<[number, number] | null>(null);
  const reduced = useReducedMotion();
  const last = labels.length - 1;
  const first = Math.min(extent?.[0] ?? 0, last);
  const end = Math.min(extent?.[1] ?? last, last);
  const active = Math.max(first, Math.min(position ?? end, end));
  const visible = series.filter(item => !hidden.includes(item.name));
  const span = Math.max(1, (times?.[end] ?? end) - (times?.[first] ?? first));
  const plotWidth = Math.max(1, size.width - edge.left - edge.right);
  const plotHeight = Math.max(1, size.height - edge.top - edge.bottom);
  const bucket = plotWidth / Math.max(1, end - first + 1);
  const x = (i: number) => edge.left + (kind === 'bar' ? (i - first + 0.5) * bucket
    : first === end ? plotWidth / 2 : ((times?.[i] ?? i) - (times?.[first] ?? first)) / span * plotWidth);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    const { width, height } = size;
    if (!element || !context || !width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    element.width = width * ratio;
    element.height = height * ratio;
    context.scale(ratio, ratio);
    let peak = 0;
    for (const item of visible) {
      for (let i = first; i <= end; i++) peak = Math.max(peak, item.values[i] ?? 0);
    }
    const magnitude = 10 ** Math.floor(Math.log10((peak || 1) / 4));
    const step = [1, 2, 2.5, 5, 10].find(value => value * magnitude >= peak / 4)! * magnitude;
    const maximum = step * 4;
    const bottom = edge.top + plotHeight;
    const y = (value: number) => bottom - value / maximum * plotHeight;
    context.font = '11px Manrope Variable, sans-serif';
    context.textAlign = 'right';
    context.textBaseline = 'middle';
    context.fillStyle = '#544f48';
    context.strokeStyle = '#d6cfc4';
    context.lineWidth = 1;
    const axis = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 2 });
    for (let tick = 0; tick <= 4; tick++) {
      const level = y(tick * step);
      context.fillText(axis.format(tick * step), edge.left - 8, level, edge.left - 10);
      context.beginPath();
      context.moveTo(edge.left, level);
      context.lineTo(width - edge.right, level);
      context.stroke();
    }
    const indices = new Set<number>();
    const ticks = Math.min(end - first + 1, Math.max(2, Math.floor(plotWidth / 100)));
    for (let tick = 0; tick < ticks; tick++) indices.add(first + Math.round((end - first) * tick / Math.max(1, ticks - 1)));
    context.textBaseline = 'top';
    let previousEdge = 0;
    for (const index of indices) {
      const text = axisLabels?.[index] ?? labels[index] ?? '';
      const textWidth = Math.min(context.measureText(text).width, 112);
      const left = Math.max(0, Math.min(width - textWidth, x(index) - textWidth / 2));
      if (left < previousEdge) continue;
      context.textAlign = 'left';
      context.fillText(text, left, bottom + 9, 112);
      previousEdge = left + textWidth + 8;
    }
    visible.forEach((item, seriesIndex) => {
      context.strokeStyle = item.color;
      context.fillStyle = item.color;
      context.lineWidth = 2;
      context.beginPath();
      let previous = -2;
      const bar = Math.max(1, Math.min(48, bucket * 0.76 / visible.length));
      for (let i = first; i <= end; i++) {
        const value = item.values[i];
        if (value == null) continue;
        const px = x(i);
        const py = y(value);
        if (kind === 'bar') {
          context.fillRect(px + (seriesIndex - visible.length / 2) * bar, py, Math.max(1, bar - 1), bottom - py);
        } else {
          const separated = i !== previous + 1 || (gap !== undefined && times &&
            times[i]! - times[previous]! > gap);
          if (separated) {
            context.fillRect(px - 1, py - 1, 2, 2);
            context.moveTo(px, py);
          } else {
            context.lineTo(px, py);
          }
          previous = i;
        }
      }
      context.stroke();
    });
    if (position !== null) {
      context.strokeStyle = '#312d26';
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(x(active), edge.top);
      context.lineTo(x(active), bottom);
      context.stroke();
    }
  });

  function inspect(event: PointerEvent<HTMLCanvasElement>) {
    if (!visible.length) return;
    const pointer = event.clientX - event.currentTarget.getBoundingClientRect().left;
    let nearest = first;
    for (let i = first + 1; i <= end; i++) {
      if (Math.abs(x(i) - pointer) < Math.abs(x(nearest) - pointer)) nearest = i;
    }
    setPosition(nearest);
  }

  function narrow() {
    const length = Math.ceil((end - first + 1) / 2);
    const center = position === null ? Math.round((first + end) / 2) : active;
    const start = Math.max(first, Math.min(center - Math.floor(length / 2), end - length + 1));
    setExtent([start, start + length - 1]);
  }

  return <div className="iq-chart">
    <div className="iq-chart-controls">
      <div className="iq-legend" role="group" aria-label={label + ' data series'}>
        {series.map(item => <button key={item.name} type="button" aria-pressed={!hidden.includes(item.name)}
          onClick={() => setHidden(current => current.includes(item.name) ? current.filter(name => name !== item.name) : [...current, item.name])}>
          <i style={{ background: item.color }} />{item.name}</button>)}
      </div>
      {zoom && <div className="iq-zoom">
        <button type="button" onClick={narrow} disabled={end - first < 3}>Zoom in</button>
        <button type="button" onClick={() => setExtent(null)} disabled={extent === null}>Reset zoom</button>
      </div>}
    </div>
    <canvas aria-hidden="true" ref={canvas} onPointerMove={event => { if (event.pointerType === 'mouse') inspect(event); }} onPointerDown={inspect}
      className={reduced ? '' : 'iq-plot-reveal'} />
    <div className="iq-inspection">
      <output id={description} aria-live="off"><strong>{labels[active]}</strong>
        {visible.map(item => <span key={item.name}>{item.name} · {item.values[active] == null ? 'Missing' : numberLabel(item.values[active]) + ' ' + unit}</span>)}
      </output>
      {first < end && <label>Inspect {label.toLowerCase()}
        <input type="range" min={first} max={end} value={active} aria-describedby={description}
          aria-valuetext={[labels[active], ...visible.map(item => item.name + ' ' + (item.values[active] == null ? 'missing' : numberLabel(item.values[active]) + ' ' + unit))].join(', ')}
          onChange={event => setPosition(Number(event.target.value))} />
      </label>}
    </div>
  </div>;
}
