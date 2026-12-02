"""Existing opponent deck drafts and AI selection; Apply uses project history."""

from .scroll_frame import add_scrollbars
from collections import Counter
import tkinter as tk
from tkinter import ttk, messagebox
from .table_sort import SortableTreeview
from . import opponents, battle_maps, uistate


class OpponentEditor:
    def __init__(self, root, project, asset_id, changed):
        self.project,self.asset_id,self.changed=project,asset_id,changed
        self.lang=opponents.name_language(project.report,project.download_map(asset_id) or battle_maps.kind(project.report['assets'][asset_id])[1])
        self.stock=project.map_baseline(asset_id);project.map_pair(asset_id)
        self.rows=opponents.slots(self.stock,self.lang)
        if not any(r['editable'] for r in self.rows):
            raise ValueError('This map has no supported existing Story Character opponent decks')
        self.selected=None;self.position=None;self.draft=[]
        self.window=w=tk.Toplevel(root);w.title('Map opponents · names, decks and AI')
        w.geometry('1040x780');w.minsize(960,680);w.transient(root);w.grab_set()
        body=ttk.Frame(w,padding=12);body.pack(fill='both',expand=True)
        body.columnconfigure(0,weight=1);body.rowconfigure(2,weight=1)
        top=ttk.Frame(body);top.grid(row=0,column=0,sticky='ew')
        ttk.Label(top,text='Opponent:').pack(side='left')
        self.choice=tk.StringVar()
        self.labels={f"Deck {r['index']+1} · player {r['player']} · {r['name']}"+(' (read-only)' if not r['editable'] else ''):r['index'] for r in self.rows}
        combo=ttk.Combobox(top,textvariable=self.choice,values=list(self.labels),state='readonly',width=48)
        combo.pack(side='left',padx=6);combo.bind('<<ComboboxSelected>>',lambda _:self.select())
        self.heading=tk.StringVar();ttk.Label(body,textvariable=self.heading).grid(row=1,column=0,sticky='w',pady=8)
        table=ttk.Frame(body);table.grid(row=2,column=0,sticky='nsew')
        self.tree=SortableTreeview(table,columns=('stock','current'),show='tree headings',selectmode='browse',height=20)
        self.tree.heading('#0',text='Position');self.tree.column('#0',width=65,stretch=False)
        for key,title in (('stock','Stock card'),('current','Draft card')):
            self.tree.heading(key,text=title);self.tree.column(key,width=380)
        bar=ttk.Scrollbar(table,command=self.tree.yview);bar.pack(side='right',fill='y')
        self.tree.configure(yscrollcommand=bar.set);self.tree.pack(fill='both',expand=True)
        add_scrollbars(self.tree, vertical=bar)
        self.tree.bind('<<TreeviewSelect>>',self.select_position)
        form=ttk.Frame(body);form.grid(row=3,column=0,sticky='ew',pady=8)
        ttk.Label(form,text='Story Character:').grid(row=2,column=0,sticky='w')
        self.sc=tk.StringVar();self.sc_combo=ttk.Combobox(form,textvariable=self.sc,state='readonly',width=48)
        self.sc_combo.grid(row=2,column=1,padx=6);self.sc_combo.bind('<<ComboboxSelected>>',lambda _:self.stage_sc())
        ttk.Label(form,text='Same faction only; cards marked ! must be replaced').grid(row=2,column=2,sticky='w')
        ttk.Label(form,text='Replacement:').grid(row=0,column=0,sticky='w')
        self.card=tk.StringVar();self.card_combo=ttk.Combobox(form,textvariable=self.card,state='readonly',width=48)
        self.card_combo.grid(row=0,column=1,padx=6)
        self.stage=ttk.Button(form,text='Set Card in Draft',command=self.stage_card);self.stage.grid(row=0,column=2,padx=6)
        ttk.Label(form,text='AI personality:').grid(row=1,column=0,sticky='w',pady=7)
        self.ai=tk.StringVar();self.ai_combo=ttk.Combobox(form,textvariable=self.ai,state='readonly',width=48)
        self.ai_combo.grid(row=1,column=1,padx=6,pady=7)
        self.ai_stock=tk.StringVar();ttk.Label(form,textvariable=self.ai_stock).grid(row=1,column=2,sticky='w')
        ttk.Label(form,text='Opponent deck name:').grid(row=3,column=0,sticky='w',pady=7)
        self.name=tk.StringVar();self.name_entry=ttk.Entry(form,textvariable=self.name,width=50)
        self.name_entry.grid(row=3,column=1,padx=6,pady=7)
        self.name_note=tk.StringVar();ttk.Label(form,textvariable=self.name_note,wraplength=290).grid(row=3,column=2,sticky='w')
        self.name.trace_add('write',lambda *_:self.name_changed())
        self.rating_note=tk.StringVar()
        ttk.Label(form,text='Opponent rating (read-only):').grid(row=4,column=0,sticky='w')
        ttk.Label(form,textvariable=self.rating_note).grid(row=4,column=1,columnspan=2,sticky='w',padx=6)
        ttk.Label(body,text='Stage replacements, then Apply Opponent to apply the whole 30-card draft and AI together without saving.\n'
                  'Only cards used by this same Story Character in verified stock decks are offered; at most 3 copies per card.\n'
                  'Names allow 15 encoded bytes; Japanese characters usually take two. Names apply to this language only. Rating and player layout stay fixed.\n'
                  'Changing opponent, Reset Draft, Undo/Redo or closing discards unapplied draft changes. Test the finished battle in game.',
                  wraplength=980).grid(row=4,column=0,sticky='w',pady=7)
        buttons=ttk.Frame(body);buttons.grid(row=5,column=0,sticky='w')
        self.apply_button=ttk.Button(buttons,text='Apply Opponent',command=self.apply);self.apply_button.pack(side='left',padx=4)
        self.restore_button=ttk.Button(buttons,text='Restore Opponent',command=self.restore);self.restore_button.pack(side='left',padx=4)
        for title,callback in (('Reset Draft',self.select),('Undo',lambda:self.action(project.undo)),('Redo',lambda:self.action(project.redo)),
                               ('Save Project',lambda:self.action(project.save,refresh=False)),('Close',self.close)):
            ttk.Button(buttons,text=title,command=callback).pack(side='left',padx=4)
        self.status=tk.StringVar();ttk.Label(body,textvariable=self.status).grid(row=6,column=0,sticky='w',pady=8)
        w.protocol('WM_DELETE_WINDOW',self.close)
        self.choice.set(next(label for label,index in self.labels.items() if next(r for r in self.rows if r['index']==index)['editable']))
        self.select()
        editable = lambda: self.stock_row['editable']
        uistate.track(w, {**uistate.project_rules(project),
                          'Set Card in Draft': lambda: editable() and self.position is not None and self.card.get() in self.card_labels,
                          'Reset Draft': lambda: editable() and (self.draft != self.current_cards or self.draft_sc != self.current_sc or self.name.get()!=self.current_name or self.ai.get()!=self.current_ai),
                          'Restore Opponent': lambda: editable() and self.restorable})

    def close(self):
        self.window.grab_release();self.window.destroy()

    def select(self):
        self.selected=self.labels[self.choice.get()];self.position=None
        stock=next(r for r in self.rows if r['index']==self.selected)
        current_data=self.project.map_bytes(self.asset_id)
        current=next(r for r in opponents.slots(current_data,self.lang) if r['index']==self.selected)
        self.draft=list(current['cards']);self.stock_row=stock;self.draft_sc=self.current_sc=current['sc']
        self.current_cards=list(current['cards']);self.restorable=(current['cards'],current['ai'],current['sc'],current['name'])!=(stock['cards'],stock['ai'],stock['sc'],stock['name'])
        self.name_editable=stock['editable']
        try:
            self.current_name=opponents.name_text(current_data,self.selected,self.lang)
        except opponents.FormatError:
            self.current_name=current['name'];self.name_editable=False
        self.name.set(self.current_name)
        self.name_entry.configure(state='normal' if self.name_editable else 'disabled')
        self.heading.set(f"Stock Story Character: {opponents.card_label(stock['sc'])} · "+('editable existing CPU deck' if stock['editable'] else 'special or unmapped deck: read-only'))
        self.sc_labels={opponents.card_label(i):i for i in (opponents.sc_choices(self.stock,self.selected) if stock['editable'] else [stock['sc']])}
        self.sc_combo.configure(values=list(self.sc_labels),state='readonly' if stock['editable'] else 'disabled')
        self.sc.set(opponents.card_label(self.draft_sc))
        self.load_candidates()
        self.ai_labels={label:ident for ident,label in opponents.ai_choices(self.stock,self.selected)} if stock['editable'] else {f"Stock ({stock['ai']})":stock['ai']}
        self.ai_combo.configure(values=list(self.ai_labels))
        self.ai.set(next(label for label,ident in self.ai_labels.items() if ident==current['ai']))
        self.current_ai=self.ai.get()
        self.ai_stock.set(f"Stock selector: {stock['ai']}")
        self.rating_note.set(f"{current['rating']} (raw) · team-rating metadata; AI difficulty effect unverified")
        for button in (self.stage,self.apply_button,self.restore_button):button.state(['!disabled' if stock['editable'] else 'disabled'])
        self.card_combo.configure(state='readonly' if stock['editable'] else 'disabled')
        self.ai_combo.configure(state='readonly' if stock['editable'] else 'disabled')
        self.draw()

    def name_changed(self):
        if not getattr(self,'name_editable',False):
            self.name_note.set('Unsupported stock encoding: read-only');return
        try:
            opponents.name_bytes(self.name.get(),self.lang)
            size=len(self.name.get().encode(opponents.name_encoding(self.lang)))
            self.name_note.set(f'{size}/15 encoded bytes · stock: {self.stock_row["name"]}')
        except opponents.FormatError as error:
            self.name_note.set(str(error))

    def load_candidates(self):
        candidates=opponents.catalog()['characters'].get(str(self.draft_sc),{}).get('cards',[])
        self.allowed=set(candidates)
        self.card_labels={opponents.card_label(i):i for i in candidates}
        self.card_combo.configure(values=list(self.card_labels));self.card.set('')

    def stage_sc(self):
        if self.sc.get() in self.sc_labels:
            self.draft_sc=self.sc_labels[self.sc.get()];self.load_candidates();self.draw()

    def draw(self):
        self.tree.delete(*self.tree.get_children())
        for pos,ident in enumerate(self.draft):
            mark='' if ident in self.allowed else '! '
            self.tree.insert('','end',iid=str(pos),text=mark+str(pos+1),values=(opponents.card_label(self.stock_row['cards'][pos]),opponents.card_label(ident)))
        if self.position is not None:self.tree.selection_set(str(self.position))
        counts=Counter(self.draft)
        self.status.set(f"{len(counts)} different cards · highest copy count {max(counts.values())} · "+('Unsaved project changes' if self.project.dirty else 'Project saved')+' · Draft changes require Apply')

    def select_position(self,_=None):
        selected=self.tree.selection()
        if selected:
            self.position=int(selected[0]);self.card.set(opponents.card_label(self.draft[self.position]))

    def stage_card(self):
        if self.position is None or self.card.get() not in self.card_labels:return
        self.draft[self.position]=self.card_labels[self.card.get()];self.draw()

    def action(self,callback,refresh=True):
        try:
            callback();self.changed()
            if refresh:self.select()
            else:self.draw()
        except Exception as error:messagebox.showerror('Cannot edit opponent',str(error),parent=self.window)

    def apply(self):
        if self.selected is not None:
            self.action(lambda:self.project.edit_map_opponent(self.asset_id,self.selected,cards=dict(enumerate(self.draft)),ai_index=self.ai_labels[self.ai.get()],
                                                              sc=self.draft_sc,name=self.name.get() if self.name_editable else None))

    def restore(self):
        if self.selected is not None:self.action(lambda:self.project.restore_map_opponent(self.asset_id,self.selected))
