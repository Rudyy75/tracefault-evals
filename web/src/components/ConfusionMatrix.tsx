export type MatrixFilter = 'all' | 'tp' | 'fp' | 'fn' | 'tn';

interface ConfusionMatrixProps {
  matrix: {
    tp: number;
    fp: number;
    tn: number;
    fn: number;
  };
  selectedCell: MatrixFilter;
  onSelectCell: (cell: MatrixFilter) => void;
}

export function ConfusionMatrix({ matrix, selectedCell, onSelectCell }: ConfusionMatrixProps) {
  const toggle = (cell: MatrixFilter) => {
    onSelectCell(selectedCell === cell ? 'all' : cell);
  };

  return (
    <div className="matrix" role="grid" aria-label="Judge vs Human confusion matrix">
      <div className="matrix__head">Human vs Judge</div>
      <div className="matrix__head">Judge: Appropriate (1)</div>
      <div className="matrix__head">Judge: Inappropriate (0)</div>

      <div className="matrix__head">Human: Appropriate (1)</div>
      <button
        type="button"
        className="matrix__btn"
        aria-pressed={selectedCell === 'tp'}
        onClick={() => toggle('tp')}
      >
        <span className="reading">{matrix.tp}</span>
        <span className="muted">True positive</span>
      </button>
      <button
        type="button"
        className="matrix__btn"
        aria-pressed={selectedCell === 'fn'}
        onClick={() => toggle('fn')}
      >
        <span className="reading">{matrix.fn}</span>
        <span className="muted">False negative</span>
      </button>

      <div className="matrix__head">Human: Inappropriate (0)</div>
      <button
        type="button"
        className={`matrix__btn ${matrix.fp > 0 ? 'matrix__btn--warn' : ''}`}
        aria-pressed={selectedCell === 'fp'}
        onClick={() => toggle('fp')}
      >
        <span className="reading">{matrix.fp}</span>
        <span className="muted">False positive</span>
      </button>
      <button
        type="button"
        className="matrix__btn"
        aria-pressed={selectedCell === 'tn'}
        onClick={() => toggle('tn')}
      >
        <span className="reading">{matrix.tn}</span>
        <span className="muted">True negative</span>
      </button>
    </div>
  );
}
