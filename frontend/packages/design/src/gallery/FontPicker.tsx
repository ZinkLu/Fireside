import { Field, RadioGroup, Select } from "@fireside/ui";
import { useId, useState } from "react";
import licenseUrl from "../assets/bilingual-font-licenses.txt?url";
import { CHINESE_FONTS, DEFAULT_MONO, DEFAULT_SELECTION, ENGLISH_FONTS, findFont, type FontChoice, type FontPickerProps } from "../fontChoices";

interface LanguagePickerProps {
  readonly label: string;
  readonly sample: string;
  readonly choices: readonly FontChoice[];
  readonly selected: FontChoice;
  readonly onSelect: (font: FontChoice) => void;
  readonly compact: boolean;
  readonly showAll: boolean;
}

function LanguagePicker({ label, sample, choices, selected, onSelect, compact, showAll }: LanguagePickerProps) {
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  const visible = showAll || expanded ? choices : choices.filter((font, index) => index < 4 || font === selected);
  const select = (value: string) => { onSelect(findFont(choices, value)); };
  const license = selected.license ?? { name: "SIL OFL 1.1", url: licenseUrl };

  return (
    <div className="wb-font-language">
      {compact ? (
        <Field label={label}>
          <Select aria-label={label} value={selected.value} onChange={select} options={[...choices]} />
        </Field>
      ) : (
        <>
          <h3>{label}</h3>
          <div id={listId}>
            <RadioGroup aria-label={label} value={selected.value} onChange={select} options={visible.map((font) => ({
              value: font.value,
              label: (
                <span className="wb-font-option">
                  <span>{font.label}</span>
                  <span aria-hidden="true" className="wb-font-option-sample" style={{
                    fontFamily: `"${font.value}", var(--font-sans)`,
                    fontVariationSettings: font.variationSettings,
                  }}>{sample}</span>
                </span>
              ),
            }))} />
          </div>
        </>
      )}
      <div className="wb-font-option-foot">
        {!compact && !showAll && (
          <button type="button" aria-controls={listId} aria-expanded={expanded} onClick={() => { setExpanded(!expanded); }}>
            {expanded ? "收起" : `查看全部 ${String(choices.length)} 款`}
          </button>
        )}
        <a href={license.url} target="_blank" rel="noreferrer" aria-label={`${selected.label}的字体许可 · ${license.name}`}>{license.name}</a>
      </div>
    </div>
  );
}

export function FontPicker({ selection, onChange, compact = false, showAll = false }: FontPickerProps & {
  readonly compact?: boolean;
  readonly showAll?: boolean;
}) {
  const { chinese, english } = selection;
  return (
    <div className="wb-font-picker">
      <div className="wb-font-languages">
        <LanguagePicker label="中文字体" sample="春风亭" choices={CHINESE_FONTS} selected={chinese}
          onSelect={(font) => { onChange({ chinese: font, english }); }} compact={compact} showAll={showAll} />
        <LanguagePicker label="英文字体" sample="Night City" choices={ENGLISH_FONTS} selected={english}
          onSelect={(font) => { onChange({ chinese, english: font }); }} compact={compact} showAll={showAll} />
      </div>
      <figure className="wb-font-sample-block" aria-label="中英混排样张">
        <figcaption className="wb-font-option-foot">
          <span aria-live="polite" aria-atomic="true">{chinese.label} × {english.label}</span>
          {(chinese !== DEFAULT_SELECTION.chinese || english !== DEFAULT_SELECTION.english) && (
            <button type="button" onClick={() => { onChange(DEFAULT_SELECTION); }}>恢复项目默认</button>
          )}
        </figcaption>
        <div className="wb-font-sample-display">春风亭 Spring Pavilion</div>
        <div className="wb-font-sample-sub">第 7 章 · Act II</div>
        <p className="wb-font-sample-body">GM 递来一张写着「Night City」的车票。米卡看了看时间，末班车还有 12 分钟。</p>
        <div className="wb-font-sample-stats">
          <span className="wb-font-sample-mono">检定 1d10 + 2 = 9 · HP 12/18</span>
          <small>等宽数字 · {english.mono ?? DEFAULT_MONO}</small>
        </div>
      </figure>
    </div>
  );
}
