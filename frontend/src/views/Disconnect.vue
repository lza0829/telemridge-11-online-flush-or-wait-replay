<template>
  <div>
    <div class="page-head">
      <div>
        <h1>断线签</h1>
        <p>断线起止与待补积压计数。</p>
      </div>
      <button class="secondary" @click="load">刷新</button>
    </div>
    <div class="panel">
      <table>
        <thead>
          <tr>
            <th>端</th>
            <th>在线</th>
            <th>断线起</th>
            <th>积压</th>
            <th>待补条</th>
            <th>上次上线处置</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.device_id">
            <td>{{ r.device_name }}</td>
            <td>
              <span class="tag" :class="r.online === '是' ? 'ok' : 'bad'">{{ r.online }}</span>
            </td>
            <td class="mono">{{ r.since || "—" }}</td>
            <td>{{ r.pending }}</td>
            <td>{{ r.pending_rows }}</td>
            <td class="mono">{{ r.last_online || "—" }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const rows = ref([]);
async function load() {
  rows.value = await api.get("/断线签");
}
onMounted(load);
</script>
