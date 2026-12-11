import React from 'react';

export const FieldWrapper: React.FC<{
  title: string;
  description?: string;
  required?: boolean;
  children: React.ReactNode;
}> = ({ title, description, required, children }) => (
  <div>
    <label className="block text-xs font-medium text-slate-200 mb-1">
      {title}
      {required && <span className="text-rose-400 ml-0.5">*</span>}
    </label>
    {children}
    {description && <p className="text-[11px] text-slate-400 mt-1 leading-relaxed">{description}</p>}
  </div>
);

