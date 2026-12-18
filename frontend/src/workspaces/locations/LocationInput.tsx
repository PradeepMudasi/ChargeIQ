import { X } from 'lucide-react';
import { useId, useRef, useState, type ComponentProps } from 'react';
import { cities } from './cities';
import './location-input.css';

type Props = Pick<ComponentProps<'input'>, 'id' | 'placeholder' | 'required' | 'aria-describedby' | 'aria-invalid'> & {
  value: string;
  label: string;
  onChange: (value: string) => void;
};

export function LocationInput({ value, label, onChange, ...inputProps }: Props) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const query = value.trim().toLowerCase().replace(/,\s*/g, ', ');
  const options = query.length < 2 ? [] : cities.filter((city) =>
    city.toLowerCase().startsWith(query) && city.toLowerCase() !== query).slice(0, 6);
  const expanded = open && options.length > 0;

  function close() {
    setOpen(false);
    setActive(-1);
  }

  function choose(city: string) {
    onChange(city);
    close();
  }

  return <div className="location-input">
    <input {...inputProps} ref={input} type="text" value={value} role="combobox" aria-label={label}
      aria-autocomplete="list" aria-expanded={expanded} aria-controls={expanded ? id : undefined}
      aria-activedescendant={expanded && active >= 0 ? `${id}-${active}` : undefined}
      autoComplete="off" maxLength={240}
      onBlur={close}
      onChange={(event) => { setActive(-1); setOpen(true); onChange(event.target.value); }}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && expanded) { event.preventDefault(); close(); }
        if (event.nativeEvent.isComposing) return;
        if (options.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
          event.preventDefault();
          setOpen(true);
          const direction = event.key === 'ArrowDown' ? 1 : -1;
          const next = active < 0 ? (direction > 0 ? 0 : options.length - 1)
            : (active + direction + options.length) % options.length;
          setActive(next);
          requestAnimationFrame(() => document.getElementById(`${id}-${next}`)?.scrollIntoView({ block: 'nearest' }));
        }
        if (expanded && event.key === 'Enter' && options[active]) {
          event.preventDefault();
          choose(options[active]);
        }
      }} />
    {value && <button type="button" className="location-clear" aria-label={`Clear ${label.toLowerCase()}`}
      onClick={() => { choose(''); input.current?.focus(); }}><X size={15} aria-hidden="true" /></button>}
    {expanded && <ul id={id} className="location-options" role="listbox" aria-label="Offline U.S. city suggestions">
      {options.map((city, index) => <li key={city} id={`${id}-${index}`} role="option" aria-selected={active === index}
        onMouseDown={(event) => event.preventDefault()} onClick={() => choose(city)}>{city}</li>)}
    </ul>}
  </div>;
}
