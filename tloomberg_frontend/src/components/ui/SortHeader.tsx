import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react';

export function SortHeader({
  col,
  label,
  sortBy,
  sortDir,
  onSort,
  className = '',
}: {
  col: string;
  label: string;
  sortBy: string;
  sortDir: 'ASC' | 'DESC';
  onSort: (col: string) => void;
  className?: string;
}) {
  const active = sortBy === col;
  return (
    <th scope="col" className={`px-3 py-2.5 font-semibold whitespace-nowrap ${className}`}>
      <button
        type="button"
        onClick={() => onSort(col)}
        className={`inline-flex items-center gap-1.5 hover:text-[var(--text-primary)] transition-colors ${
          active ? 'text-[var(--accent)]' : 'text-[var(--text-secondary)]'
        }`}
      >
        <span>{label}</span>
        {active ? (
          sortDir === 'ASC' ? (
            <ArrowUp className="w-3.5 h-3.5" aria-hidden="true" />
          ) : (
            <ArrowDown className="w-3.5 h-3.5" aria-hidden="true" />
          )
        ) : (
          <ArrowUpDown className="w-3 h-3 opacity-50" aria-hidden="true" />
        )}
      </button>
    </th>
  );
}
