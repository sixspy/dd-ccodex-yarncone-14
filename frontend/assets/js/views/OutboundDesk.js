(function () {
  window.OutboundDesk = {
    data() {
      return { lots: [], slips: [], lotId: null, err: "", ok: "" };
    },
    methods: {
      async refresh() {
        try {
          const [c, s] = await Promise.all([YarnApi.listCones(), YarnApi.listSlips()]);
          this.lots = (c.items || []).filter((l) => l.status === "finished" || l.status === "dyed");
          this.slips = s.items || [];
        } catch (e) {
          this.err = e.message;
        }
      },
      async sign() {
        this.err = "";
        this.ok = "";
        if (!this.lotId) {
          this.err = "请选择可出库纱批";
          return;
        }
        const target = this.lots.find((l) => l.id === this.lotId);
        // 前端先拦一道：未对齐/未记账的米数不得放行（后端另有硬闸）。
        if (!target || target.meters_aligned !== true) {
          this.err = "上筒米数与下筒米数须同笔对齐，未对齐禁止放行出库";
          return;
        }
        try {
          const r = await YarnApi.signOutbound(this.lotId);
          this.ok = "出库签 " + r.slip_code;
          await this.refresh();
        } catch (e) {
          this.err = e.message;
        }
      },
      alignText(lot) {
        if (!lot || lot.meters_aligned === null || lot.meters_aligned === undefined) {
          return "未记账";
        }
        if (lot.meters_aligned === true) {
          return "已对齐";
        }
        const d = lot.meter_delta === null || lot.meter_delta === undefined
          ? ""
          : `（差 ${Number(lot.meter_delta).toFixed(1)} m）`;
        return "未对齐" + d;
      },
      alignClass(lot) {
        if (!lot || lot.meters_aligned === null || lot.meters_aligned === undefined) {
          return "lamp lamp-none";
        }
        return lot.meters_aligned === true ? "lamp lamp-ok" : "lamp lamp-bad";
      },
      metersText(lot) {
        if (!lot || lot.upper_meters === null || lot.upper_meters === undefined) {
          return "未记账";
        }
        const u = Number(lot.upper_meters).toFixed(0);
        const l = lot.lower_meters === null || lot.lower_meters === undefined
          ? "—"
          : Number(lot.lower_meters).toFixed(0);
        return `上 ${u} m / 下 ${l} m`;
      },
    },
    mounted() {
      this.refresh();
    },
    template: `
      <div class="panel">
        <div class="panel-head">出库签台</div>
        <div style="padding:16px;display:flex;gap:12px;flex-wrap:wrap">
          <select v-model="lotId" style="padding:8px;border-radius:8px;min-width:280px">
            <option :value="null">选择纱批</option>
            <option v-for="l in lots" :key="l.id" :value="l.id" :disabled="l.meters_aligned !== true">
              {{ l.lot_code }} · {{ l.color_name }} · {{ alignText(l) }}
            </option>
          </select>
          <button class="btn btn-primary" @click="sign">盖出库签</button>
          <span class="err" v-if="err">{{ err }}</span>
          <span style="color:var(--ok)" v-if="ok">{{ ok }}</span>
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr><th>签号</th><th>纱批</th><th>捻度印</th><th>放行</th></tr></thead>
            <tbody>
              <tr v-for="s in slips" :key="s.id">
                <td>{{ s.slip_code }}</td>
                <td>{{ s.lot_id }}</td>
                <td>{{ s.twist_printed ? s.twist_value : '未印' }}</td>
                <td>{{ s.released ? '是' : '否' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="table-wrap">
          <table class="data">
            <thead><tr><th>纱批</th><th>上筒米数</th><th>下筒米数</th><th>班次米数差</th><th>对齐灯</th><th>可放行</th></tr></thead>
            <tbody>
              <tr v-for="l in lots" :key="'m' + l.id">
                <td>{{ l.lot_code }}</td>
                <td>{{ l.upper_meters === null || l.upper_meters === undefined ? '—' : Number(l.upper_meters).toFixed(0) + ' m' }}</td>
                <td>{{ l.lower_meters === null || l.lower_meters === undefined ? '—' : Number(l.lower_meters).toFixed(0) + ' m' }}</td>
                <td :class="l.meters_aligned === false ? 'meter-bad' : ''">
                  {{ l.meter_delta === null || l.meter_delta === undefined ? '—' : Number(l.meter_delta).toFixed(1) + ' m' }}
                </td>
                <td><span :class="alignClass(l)"></span> {{ alignText(l) }}</td>
                <td>{{ l.meters_aligned === true ? '是' : '否' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    `,
  };
})();