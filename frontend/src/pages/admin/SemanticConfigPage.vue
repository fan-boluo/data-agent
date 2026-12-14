<template>
  <div id="semanticConfigPage" class="page-shell page-shell--fixed">
      <a-tabs v-model:activeKey="activeTab" @change="handleTabChange">
        <!-- ══════════════ 指标卡 ══════════════ -->
        <a-tab-pane key="metrics" tab="指标卡">
          <div class="toolbar">
            <span class="filter-label">仓库</span>
            <a-select
              v-model:value="datasourceId"
              style="width: 200px"
              placeholder="选择仓库"
              :options="datasourceOptions"
              allow-clear
              @change="handleDatasourceChange"
            />
            <span class="filter-label">选择模式</span>
            <a-select
              v-model:value="metricSchema"
              style="width: 160px"
              placeholder="请选择模式"
              :options="schemaOptions"
              @change="handleMetricSchemaChange"
            />
            <a-button @click="openReadiness()" :loading="readinessLoading">
              就绪体检
            </a-button>
            <a-button type="primary" @click="openMetricModal()">
              新建指标
            </a-button>
          </div>
          <BaseTable
            row-key="id"
            size="small"
            :loading="metricLoading"
            :columns="metricColumns"
            :data-source="metrics"
            :scroll="{ x: 1640 }"
            :locale="{ emptyText: metricSchema ? '暂无数据' : '请先选择仓库与模式' }"
          >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'bizName'">
              <span v-if="record.bizName">{{ record.bizName }}</span>
              <span v-else class="subtle-text">-</span>
            </template>
            <template v-else-if="column.dataIndex === 'tableName'">
              <span v-if="record.tableName" class="mono">{{ record.tableName }}</span>
              <span v-else class="subtle-text">-</span>
            </template>
            <template v-else-if="column.dataIndex === 'familyId'">
              <a-tag v-if="record.familyId">{{ record.familyId }}</a-tag>
              <span v-else class="subtle-text">-</span>
            </template>
            <template v-else-if="column.dataIndex === 'expression'">
              <span class="mono ellipsis">{{ formatMetricExpression(record.expression) }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'dimensions'">
              <a-tag v-for="dim in record.dimensions" :key="dim">{{ dim }}</a-tag>
              <span v-if="!record.dimensions?.length" class="subtle-text">-</span>
            </template>
            <template v-else-if="column.dataIndex === 'status'">
              <a-tag :color="statusColor(record.status)">{{ statusLabel(record.status) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <a-space :size="8" wrap>
                <a-button type="link" size="small" @click="openMetricModal(record)">编辑</a-button>
                <a-popconfirm
                  v-if="record.status === 'draft'"
                  title="审核通过后该指标才参与就绪判定与检索，确定？"
                  @confirm="setMetricStatus(record, 'verified')"
                >
                  <a-button type="link" size="small">审核</a-button>
                </a-popconfirm>
                <a-popconfirm
                  v-else-if="record.status === 'verified'"
                  title="取消审核将退回草稿，确定？"
                  @confirm="setMetricStatus(record, 'draft')"
                >
                  <a-button type="link" size="small">取消审核</a-button>
                </a-popconfirm>
                <a-popconfirm
                  v-if="record.status !== 'deprecated'"
                  title="下架后该指标不再计入就绪判定，确定？"
                  @confirm="setMetricStatus(record, 'deprecated')"
                >
                  <a-button type="link" size="small" danger>下架</a-button>
                </a-popconfirm>
                <a-popconfirm
                  v-else
                  title="恢复为草稿后可重新审核，确定？"
                  @confirm="setMetricStatus(record, 'draft')"
                >
                  <a-button type="link" size="small">恢复草稿</a-button>
                </a-popconfirm>
              </a-space>
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 表与列 ══════════════ -->
      <a-tab-pane key="tables" tab="表与列">
        <div class="toolbar">
          <span class="filter-label">仓库</span>
          <a-select
            v-model:value="datasourceId"
            style="width: 160px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="schemaFilter"
            style="width: 140px"
            placeholder="请选择模式"
            :options="schemaOptions"
            @change="handleSchemaChange"
          />
          <span class="filter-label">表名</span>
          <a-input
            v-model:value="tableKeyword"
            placeholder="表名或表注释"
            style="width: 180px"
            allow-clear
            @press-enter="handleSearchTables"
          />
          <a-button type="primary" :loading="tableLoading" @click="handleSearchTables">查询</a-button>
        </div>

        <BaseTable
          row-key="id"
          size="small"
          :loading="tableLoading"
          :columns="tableColumns"
          :data-source="tables"
          :scroll="{ x: 910 }"
          :locale="{ emptyText: schemaFilter ? '暂无数据' : '请先选择仓库与 Schema' }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'name'">
              <span class="mono">{{ record.name }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'annotated'">
              {{ record.columnAnnotated }}/{{ record.columnTotal }}
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <!-- 操作列只做可点击文字，不显示按钮外框 -->
              <a-space :size="14">
                <a-button type="link" size="small" @click.stop="openTableModal(record)">表标注</a-button>
                <a-button type="link" size="small" @click.stop="loadColumns(record)">列标注</a-button>
              </a-space>
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 关系边 ══════════════ -->
      <a-tab-pane key="relations" tab="关系边">
        <div class="toolbar">
          <span class="filter-label">仓库</span>
          <a-select
            v-model:value="datasourceId"
            style="width: 200px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="relationSchema"
            style="width: 160px"
            placeholder="全部模式"
            :options="schemaOptions"
            allow-clear
            @change="handleRelationSchemaChange"
          />
          <a-button
            size="small"
            type="primary"
            ghost
            :disabled="!datasourceId"
            :loading="relationBatchLoading"
            @click="batchToggleRelations(true)"
          >全部核验</a-button>
          <a-button
            size="small"
            :disabled="!datasourceId"
            :loading="relationBatchLoading"
            @click="batchToggleRelations(false)"
          >全部取消</a-button>
          <span class="subtle-text">共 {{ relations.length }} 条关系边</span>
        </div>
        <BaseTable
          row-key="id"
          size="small"
          :loading="relationLoading"
          :columns="relationColumns"
          :data-source="relations"
          :scroll="{ x: 900 }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'edge'">
              <span class="mono">{{ record.fromSchema }}.{{ record.fromTable }}</span>
              <span class="subtle-text"> → </span>
              <span class="mono">{{ record.toSchema }}.{{ record.toTable }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'columns'">
              <span class="mono tiny">{{ record.fromColumns.join(',') }} → {{ record.toColumns.join(',') }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'verified'">
              <a-switch :checked="record.verified" size="small" @change="toggleRelation(record, $event)" />
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 采集 ══════════════ -->
      <a-tab-pane key="crawl" tab="采集">
        <a-card class="panel-card" size="small" title="元数据采集">
          <div class="toolbar">
            <span class="filter-label">仓库</span>
            <a-select
              v-model:value="datasourceId"
              style="width: 160px"
              placeholder="选择仓库"
              :options="datasourceOptions"
              allow-clear
              @change="handleDatasourceChange"
            />
            <span class="filter-label">选择模式</span>
            <a-select
              v-model:value="crawlSchema"
              style="width: 160px"
              placeholder="全部模式"
              :options="schemaOptions"
              allow-clear
            />
            <a-button type="primary" :loading="crawling" @click="handleCrawl">
              开始采集
            </a-button>
          </div>
          <div class="crawl-meta">
            <span>最后采集时间：</span>
            <span class="crawl-time">
              {{ currentDatasource?.lastCrawlAt ? formatTime(currentDatasource.lastCrawlAt) : '暂无记录' }}
            </span>
          </div>
          <div class="crawl-desc">
            <p>采集会读取目标库的 schema、表、列与主外键关系，写入语义层元数据库，作为标注与问答的底座。</p>
            <p>采集只覆盖结构信息，已人工标注的列角色、同义词、值域与业务描述不会被冲掉；新表默认为草稿，需在「表与列」中完成表标注后才参与问数。</p>
            <p>「选择模式」为空时采集整库；指定模式时只刷新该 schema 的表与关系，其他 schema 不受影响。</p>
          </div>
        </a-card>
      </a-tab-pane>

      <!-- ══════════════ 权限配置 ══════════════ -->
      <a-tab-pane key="policy" tab="权限配置">
        <div class="toolbar">
          <span class="filter-label">仓库</span>
          <a-select
            v-model:value="datasourceId"
            style="width: 200px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="policySchema"
            style="width: 160px"
            placeholder="全部模式"
            :options="schemaOptions"
            allow-clear
            @change="() => loadPolicySubTab()"
          />
          <a-tag color="blue">业务角色 → 数据范围 → 行/列权限</a-tag>
          <span class="subtle-text">权限配置由业务库管理员维护，改动实时生效</span>
        </div>
        <a-tabs v-model:value="policySubTab" size="small" @change="onPolicySubTabChange">
          <!-- 业务角色 -->
          <a-tab-pane key="bizRoles" tab="业务角色">
            <div class="toolbar">
              <a-button type="primary" size="small" :disabled="!datasourceId" @click="openBizRoleModal()">新建角色</a-button>
              <span class="subtle-text">按仓库/模式过滤角色；空模式=不限模式的角色也一并展示</span>
            </div>
            <BaseTable row-key="id" size="small" :loading="policyLoading" :columns="bizRoleColumns" :data-source="bizRoles" :scroll="{ x: 900 }">
              <template #bodyCell="{ column, record }">
                <template v-if="column.dataIndex === 'roleCode'"><span class="mono">{{ record.roleCode }}</span></template>
                <template v-else-if="column.dataIndex === 'schemaName'">
                  <span v-if="record.schemaName" class="mono">{{ record.schemaName }}</span>
                  <span v-else class="subtle-text">不限</span>
                </template>
                <template v-else-if="column.dataIndex === 'enabled'">
                  <a-tag :color="record.enabled ? 'green' : 'default'">{{ record.enabled ? '启用' : '停用' }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'action'">
                  <a-space :size="12">
                    <a-button type="link" size="small" @click="openMemberModal(record)">成员({{ record.memberCount }})</a-button>
                    <a-button type="link" size="small" @click="openBizRoleModal(record)">编辑</a-button>
                    <a-popconfirm :title="record.enabled ? '停用后该角色不再参与权限解析，确定？' : '重新启用该角色？'" @confirm="toggleBizRoleEnabled(record)">
                      <a-button type="link" size="small" :danger="record.enabled">{{ record.enabled ? '停用' : '启用' }}</a-button>
                    </a-popconfirm>
                  </a-space>
                </template>
              </template>
            </BaseTable>
          </a-tab-pane>

          <!-- 数据范围 -->
          <a-tab-pane key="roleScopes" tab="数据范围">
            <div class="toolbar">
              <a-button type="primary" size="small" @click="openRoleScopeModal()">新建范围</a-button>
              <span class="subtle-text">主体（角色/用户）× 维度 → 允许值集合；维度名须与行策略 scopeDim 一致</span>
            </div>
            <BaseTable row-key="id" size="small" :loading="policyLoading" :columns="roleScopeColumns" :data-source="roleScopes" :scroll="{ x: 900 }">
              <template #bodyCell="{ column, record }">
                <template v-if="column.dataIndex === 'scopeValues'">
                  <a-tag v-for="v in record.scopeValues" :key="v">{{ v }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'enabled'">
                  <a-tag :color="record.enabled ? 'green' : 'default'">{{ record.enabled ? '启用' : '停用' }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'action'">
                  <a-popconfirm title="删除该数据范围？" @confirm="removeRoleScope(record)">
                    <a-button type="link" size="small" danger>删除</a-button>
                  </a-popconfirm>
                </template>
              </template>
            </BaseTable>
          </a-tab-pane>

          <!-- 行权限 -->
          <a-tab-pane key="rowPolicies" tab="行权限">
            <div class="toolbar">
              <a-button type="primary" size="small" :disabled="!datasourceId" @click="openRowPolicyModal()">新建行策略</a-button>
              <span class="subtle-text">声明表的权限维度与物理列；required=是时无权限拒绝查询（fail-closed）</span>
            </div>
            <BaseTable row-key="id" size="small" :loading="policyLoading" :columns="rowPolicyColumns" :data-source="rowPolicies" :scroll="{ x: 1000 }">
              <template #bodyCell="{ column, record }">
                <template v-if="column.dataIndex === 'table'"><span class="mono">{{ record.schemaName }}.{{ record.tableName }}</span></template>
                <template v-else-if="column.dataIndex === 'required'">
                  <a-tag :color="record.required ? 'red' : 'default'">{{ record.required ? '强制' : '可选' }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'enabled'">
                  <a-tag :color="record.enabled ? 'green' : 'default'">{{ record.enabled ? '启用' : '停用' }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'action'">
                  <a-popconfirm title="删除该行策略？" @confirm="removeRowPolicy(record)">
                    <a-button type="link" size="small" danger>删除</a-button>
                  </a-popconfirm>
                </template>
              </template>
            </BaseTable>
          </a-tab-pane>

          <!-- 列权限 -->
          <a-tab-pane key="columnPolicies" tab="列权限">
            <div class="toolbar">
              <a-button type="primary" size="small" :disabled="!datasourceId" @click="openColumnPolicyModal()">新建列策略</a-button>
              <span class="subtle-text">hidden=隐藏列；masked=脱敏（hash/truncate/null）</span>
            </div>
            <BaseTable row-key="id" size="small" :loading="policyLoading" :columns="columnPolicyColumns" :data-source="columnPolicies" :scroll="{ x: 1100 }">
              <template #bodyCell="{ column, record }">
                <template v-if="column.dataIndex === 'column'"><span class="mono">{{ record.schemaName }}.{{ record.tableName }}.{{ record.columnName }}</span></template>
                <template v-else-if="column.dataIndex === 'policyType'">
                  <a-tag :color="record.policyType === 'hidden' ? 'red' : 'orange'">{{ record.policyType }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'enabled'">
                  <a-tag :color="record.enabled ? 'green' : 'default'">{{ record.enabled ? '启用' : '停用' }}</a-tag>
                </template>
                <template v-else-if="column.dataIndex === 'action'">
                  <a-popconfirm title="删除该列策略？" @confirm="removeColumnPolicy(record)">
                    <a-button type="link" size="small" danger>删除</a-button>
                  </a-popconfirm>
                </template>
              </template>
            </BaseTable>
          </a-tab-pane>
        </a-tabs>
      </a-tab-pane>
    </a-tabs>

    <!-- 列标注编辑弹窗：逐列改角色/聚合/同义词/值域 -->
    <a-modal
      v-model:open="columnModalOpen"
      :title="activeTable ? `列标注 · ${activeTable.schemaName}.${activeTable.name}` : '列标注'"
      width="1080px"
      :confirm-loading="columnSaving"
      ok-text="保存全部"
      cancel-text="关闭"
      @ok="saveAllColumns"
      destroy-on-close
    >
      <BaseTable
        row-key="id"
        size="small"
        :loading="columnLoading"
        :columns="columnColumns"
        :data-source="columnRows"
        :scroll="{ x: 1040 }"
        :fill-height="false"
        :body-height="420"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'name'">
            <span class="mono">{{ record.name }}</span>
            <div class="subtle-text tiny">{{ record.dataType }}<span v-if="record.comment"> · {{ record.comment }}</span></div>
          </template>
          <template v-else-if="column.dataIndex === 'role'">
            <a-select v-model:value="record.role" size="small" style="width: 120px" :options="roleOptions" />
          </template>
          <template v-else-if="column.dataIndex === 'defaultAgg'">
            <a-input v-model:value="record.defaultAgg" size="small" placeholder="sum/avg/count" style="width: 110px" />
          </template>
          <template v-else-if="column.dataIndex === 'synonyms'">
            <a-input v-model:value="record.synonymsText" size="small" placeholder="逗号分隔" style="width: 160px" />
          </template>
          <template v-else-if="column.dataIndex === 'valueDomain'">
            <a-input v-model:value="record.valueDomainText" size="small" placeholder='["A","B"] 或 {"标准":["别名"]}' style="width: 240px" />
          </template>
        </template>
      </BaseTable>
    </a-modal>

    <!-- 指标卡编辑 -->
    <a-modal
      v-model:open="metricModalOpen"
      :title="metricForm.id ? '编辑指标卡' : '新建指标卡'"
      :confirm-loading="metricSaving"
      width="680px"
      :body-style="{ maxHeight: '65vh', overflowY: 'auto' }"
      @ok="saveMetric"
    >
      <a-form layout="vertical">
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="指标名" required>
              <a-input v-model:value="metricForm.name" placeholder="如：销售额" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="模式" required>
              <a-select
                v-model:value="metricForm.schemaName"
                :options="schemaOptions"
                @change="handleFormSchemaChange"
              />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="业务名">
              <a-input v-model:value="metricForm.bizName" placeholder="如：销售额" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="表名">
              <a-input v-model:value="metricForm.tableName" placeholder="如：payment" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="状态">
              <a-space>
                <a-tag :color="statusColor(metricForm.status)">{{ statusLabel(metricForm.status) }}</a-tag>
                <span class="subtle-text">{{ metricForm.id ? '状态由列表操作变更' : '新建后为草稿' }}</span>
              </a-space>
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="单位">
              <a-input v-model:value="metricForm.unit" placeholder="元/人/件/%" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="度量定义">
          <a-row :gutter="8">
            <a-col :span="10">
              <a-select
                v-model:value="metricForm.exprField"
                show-search
                placeholder="度量字段（列）"
                :options="measureColumnOptions"
              />
            </a-col>
            <a-col :span="8">
              <a-select
                v-model:value="metricForm.exprAggregator"
                placeholder="聚合算子"
                :options="aggregatorOptions"
              />
            </a-col>
            <a-col :span="6">
              <div class="additive-switch">
                <a-switch v-model:checked="metricForm.exprAdditive" />
                <span>可加</span>
              </div>
            </a-col>
          </a-row>
          <div class="field-hint">结构化度量：字段来自已登记列，算子限定为 SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN，不接受自由 SQL。</div>
        </a-form-item>
        <a-form-item label="派生公式（与度量定义二选一）">
          <a-input v-model:value="metricForm.formulaText" placeholder='如 {"op":"DIVIDE","left":{"metric":"sales_amount"}}' />
          <div class="field-hint">派生指标留空上方度量定义，仅填公式树 JSON；公式执行见 B4，当前仅登记。</div>
        </a-form-item>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="默认时间字段">
              <a-select
                v-model:value="metricForm.defaultTimeField"
                show-search
                allow-clear
                placeholder="从时间列中选择"
                :options="timeColumnOptions"
              />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="可下钻维度">
              <a-select
                v-model:value="metricForm.dimensions"
                mode="multiple"
                show-search
                allow-clear
                placeholder="从列中选择"
                :options="allColumnOptions"
              />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="行粒度">
              <a-input v-model:value="metricForm.grain" placeholder="如：每条支付记录一行" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="指标族">
              <a-input v-model:value="metricForm.familyId" placeholder="如：revenue_family" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="口径负责人">
              <a-input v-model:value="metricForm.owner" placeholder="业务 owner" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="生效日">
              <a-input v-model:value="metricForm.effectiveFrom" placeholder="YYYY-MM-DD，可留空" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="输出格式">
              <a-input v-model:value="metricForm.outputFormat" placeholder="如：percent，普通数值留空" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="来源类型">
              <a-select v-model:value="metricForm.sourceType" :options="sourceTypeOptions" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="判别说明">
          <a-textarea v-model:value="metricForm.discriminator" :rows="2" placeholder="口径差异说明，用于生成澄清问句" />
        </a-form-item>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="易混指标">
              <a-input v-model:value="metricForm.confusableWithText" placeholder="逗号分隔的指标名" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="示例问法">
              <a-input v-model:value="metricForm.examplesText" placeholder="逗号分隔，至少 3 条" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="同义词">
              <a-input v-model:value="metricForm.synonymsText" placeholder="逗号分隔" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="默认过滤">
              <a-input v-model:value="metricForm.defaultFilters" placeholder="SQL 片段，可留空" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="业务定义">
          <a-textarea v-model:value="metricForm.definition" :rows="2" placeholder="口径说明" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 表注释 / 业务描述编辑 -->
    <a-modal
      v-model:open="tableModalOpen"
      :title="tableForm.label ? `编辑表 · ${tableForm.label}` : '编辑表'"
      :confirm-loading="tableSaving"
      width="560px"
      @ok="saveTable"
    >
      <a-form layout="vertical">
        <a-form-item label="表注释">
          <a-input v-model:value="tableForm.comment" placeholder="一句话说明这张表存什么" />
        </a-form-item>
        <a-form-item label="业务描述">
          <a-textarea v-model:value="tableForm.businessDesc" :rows="3" placeholder="这张表一行代表什么、边界与口径" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 权限配置：业务角色 -->
    <a-modal v-model:open="bizRoleModalOpen" :title="bizRoleForm.id ? '编辑业务角色' : '新建业务角色'" :confirm-loading="policySaving" width="480px" @ok="saveBizRole">
      <a-form layout="vertical">
        <a-form-item label="角色编码" required><a-input v-model:value="bizRoleForm.roleCode" placeholder="如 car_sales_east（小写字母/数字/下划线）" :disabled="!!bizRoleForm.id" /></a-form-item>
        <a-form-item label="角色名称" required><a-input v-model:value="bizRoleForm.roleName" placeholder="如 华东销售" /></a-form-item>
        <a-form-item label="归属模式">
          <a-select v-model:value="bizRoleForm.schemaName" :options="schemaOptions" allow-clear placeholder="不限模式（所有模式可见）" />
          <span class="subtle-text">选定模式后，仅在该模式下展示；留空则所有模式可见</span>
        </a-form-item>
        <a-form-item label="描述"><a-textarea v-model:value="bizRoleForm.description" :rows="2" /></a-form-item>
        <a-form-item label="启用"><a-switch v-model:checked="bizRoleForm.enabled" /></a-form-item>
      </a-form>
    </a-modal>

    <!-- 权限配置：角色成员（左右穿梭，参考角色管理页） -->
    <a-modal
      v-model:open="memberModalOpen"
      :title="`设置成员 · ${activeBizRole?.roleCode || ''}`"
      :confirm-loading="policySaving"
      width="860px"
      @ok="saveMembers"
      @cancel="memberModalOpen = false"
    >
      <div class="transfer">
        <div class="transfer-panel">
          <div class="panel-header">
            <span>候选用户</span>
            <span class="panel-count">{{ leftUsers.length }}</span>
          </div>
          <a-input-search
            v-model:value="memberSearch"
            placeholder="输入账号或用户名搜索"
            allow-clear
            class="member-search"
            @search="fetchMemberCandidates"
          />
          <div class="panel-body">
            <a-table
              :columns="memberColumns"
              :data-source="leftUsers"
              :pagination="false"
              :row-selection="{ selectedRowKeys: leftSelected, onChange: onLeftSelect }"
              row-key="id"
              size="small"
              :scroll="{ y: 300 }"
            />
          </div>
        </div>
        <div class="transfer-actions">
          <a-button type="primary" :disabled="!leftSelected.length" @click="moveMembersRight">
            <RightOutlined />
          </a-button>
          <a-button :disabled="!rightSelected.length" @click="moveMembersLeft">
            <LeftOutlined />
          </a-button>
        </div>
        <div class="transfer-panel">
          <div class="panel-header">
            <span>角色成员</span>
            <span class="panel-count">{{ rightUsers.length }}</span>
          </div>
          <div class="panel-body panel-body--offset">
            <a-table
              :columns="memberColumns"
              :data-source="rightUsers"
              :pagination="false"
              :row-selection="{ selectedRowKeys: rightSelected, onChange: onRightSelect }"
              row-key="id"
              size="small"
              :scroll="{ y: 362 }"
            />
          </div>
        </div>
      </div>
      <p class="subtle-text member-hint">点箭头移动成员，保存后一次性覆盖该角色成员</p>
    </a-modal>

    <!-- 权限配置：数据范围 -->
    <a-modal v-model:open="roleScopeModalOpen" title="新建数据范围" :confirm-loading="policySaving" width="480px" @ok="saveRoleScope">
      <a-form layout="vertical">
        <a-form-item label="主体类型"><a-select v-model:value="roleScopeForm.subjectType" :options="subjectTypeOptions" /></a-form-item>
        <a-form-item label="主体 ID"><a-input v-model:value="roleScopeForm.subjectId" placeholder="角色编码或用户 ID（主体类型为 all 时留空）" /></a-form-item>
        <a-form-item label="生效数据集">
          <a-select v-model:value="roleScopeForm.datasourceId" :options="roleScopeDsOptions" />
          <span class="field-hint">全局范围会命中所有数据集；user/all 主体建议按数据集分别配置</span>
        </a-form-item>
        <a-form-item label="维度 scopeDim" required><a-input v-model:value="roleScopeForm.scopeDim" placeholder="如 branch_id（须与行策略一致）" /></a-form-item>
        <a-form-item label="范围类型"><a-select v-model:value="roleScopeForm.scopeType" :options="scopeTypeOptions" /></a-form-item>
        <a-form-item label="允许值"><a-textarea v-model:value="roleScopeText" :rows="4" placeholder="每行一个值；scopeType=all 时可留空" /></a-form-item>
        <a-form-item label="启用"><a-switch v-model:checked="roleScopeForm.enabled" /></a-form-item>
      </a-form>
    </a-modal>

    <!-- 权限配置：行策略 -->
    <a-modal v-model:open="rowPolicyModalOpen" title="新建行权限策略" :confirm-loading="policySaving" width="480px" @ok="saveRowPolicy">
      <a-form layout="vertical">
        <a-form-item label="表" required><a-input v-model:value="rowPolicyForm.tableName" placeholder="物理表名，如 vehicle_stock" /></a-form-item>
        <a-form-item label="Schema"><a-input v-model:value="rowPolicyForm.schemaName" placeholder="如 car_biz" /></a-form-item>
        <a-form-item label="权限维度 scopeDim" required><a-input v-model:value="rowPolicyForm.scopeDim" placeholder="逻辑维度，如 branch_id" /></a-form-item>
        <a-form-item label="物理列 scopeField" required><a-input v-model:value="rowPolicyForm.scopeField" placeholder="该表的物理列名，如 sales_branch_id" /></a-form-item>
        <a-form-item label="范围类型"><a-select v-model:value="rowPolicyForm.scopeType" :options="scopeTypeOptions" /></a-form-item>
        <a-form-item label="强制（fail-closed）"><a-switch v-model:checked="rowPolicyForm.required" /></a-form-item>
        <a-form-item label="启用"><a-switch v-model:checked="rowPolicyForm.enabled" /></a-form-item>
      </a-form>
    </a-modal>

    <!-- 权限配置：列策略 -->
    <a-modal v-model:open="columnPolicyModalOpen" title="新建列权限策略" :confirm-loading="policySaving" width="480px" @ok="saveColumnPolicy">
      <a-form layout="vertical">
        <a-form-item label="模式">
          <a-select
            v-model:value="columnPolicyForm.schemaName"
            :options="schemaOptions"
            allow-clear
            show-search
            placeholder="先选模式"
            @change="onColumnPolicySchemaChange"
          />
        </a-form-item>
        <a-form-item label="表" required>
          <a-select
            v-model:value="columnPolicyForm.tableName"
            :options="policyTableOptions"
            :disabled="!columnPolicyForm.schemaName"
            show-search
            :filter-option="filterOption"
            placeholder="选择模式后可选表（输入可模糊匹配）"
            @change="onColumnPolicyTableChange"
          />
        </a-form-item>
        <a-form-item label="列" required>
          <a-select
            v-model:value="columnPolicyForm.columnName"
            :options="policyColumnOptions"
            :disabled="!columnPolicyForm.tableName"
            show-search
            :filter-option="filterOption"
            placeholder="选择表后可选列（输入可模糊匹配）"
          />
        </a-form-item>
        <a-form-item label="策略类型"><a-select v-model:value="columnPolicyForm.policyType" :options="policyTypeOptions" /></a-form-item>
        <a-form-item v-if="columnPolicyForm.policyType === 'masked'" label="脱敏规则"><a-select v-model:value="columnPolicyForm.maskRule" :options="maskRuleOptions" /></a-form-item>
        <a-form-item label="主体类型">
          <a-select v-model:value="columnPolicyForm.subjectType" :options="subjectTypeOptions" />
          <span class="field-hint">策略对谁生效：角色 / 指定用户 / 全部人。选「角色」或「用户」时需填主体 ID。</span>
        </a-form-item>
        <a-form-item v-if="columnPolicyForm.subjectType !== 'all'" :label="columnPolicyForm.subjectType === 'role' ? '角色 ID' : '用户 ID'">
          <a-input
            v-model:value="columnPolicyForm.subjectId"
            :placeholder="columnPolicyForm.subjectType === 'role' ? '业务角色 id（数字，见业务角色列表）' : 'platform 用户 id，如 user_0003'"
          />
          <span class="field-hint">这里的规则生效范围 = 主体 × 该列；role 主体填 biz_role 的数字 id（与数据范围里的主体 ID 一致）。</span>
        </a-form-item>
        <a-form-item label="启用"><a-switch v-model:checked="columnPolicyForm.enabled" /></a-form-item>
      </a-form>
    </a-modal>

    <!-- 就绪体检：只展示当前选择模式的结果 -->
    <a-modal v-model:open="readinessOpen" title="语义层就绪体检" width="760px" :footer="null">
      <div v-if="readinessData" class="readiness-summary">
        数据源 <b>{{ readinessData.datasource }}</b> · 模式 <b>{{ metricSchema }}</b> · 当前状态
        <a-tag :color="readinessStatusColor(readinessData.level)">{{ readinessStatusLabel(readinessData.level) }}</a-tag>
      </div>
      <a-collapse v-if="readinessData?.schemas.length" :default-active-key="readinessData.schemas.map((s) => s.schemaName)">
        <a-collapse-panel
          v-for="s in readinessData.schemas"
          :key="s.schemaName"
          :header="`${s.schemaName}（表 ${s.tableVerified}/${s.tableTotal} · 列标注 ${s.columnAnnotated}/${s.columnTotal} · 已核验指标 ${s.verifiedMetricCount}）`"
        >
          <div class="readiness-checks">
            <div v-for="c in s.checks" :key="c.name" class="readiness-check">
              <span :class="c.passed ? 'ok' : 'fail'">{{ c.passed ? '✓' : '✗' }}</span>
              <span>{{ c.name }}：{{ c.detail }}</span>
            </div>
          </div>
          <div v-if="s.gaps.length" class="readiness-gaps">
            <b>待补：</b>
            <ul><li v-for="(g, i) in s.gaps" :key="i">{{ g }}</li></ul>
          </div>
          <div v-else class="readiness-ok">当前模式已达标</div>
        </a-collapse-panel>
      </a-collapse>
      <a-empty v-else description="所选模式暂无体检数据" />
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import { LeftOutlined, RightOutlined } from '@ant-design/icons-vue'
import { listUserVoByPage } from '@/api/userController'
import {
  batchUpdateSemanticColumns,
  batchUpdateSemanticRelations,
  createSemanticMetric,
  crawlSemanticDatasource,
  deleteColumnPolicy,
  deleteRoleScope,
  deleteRowPolicy,
  getBizRoleMembers,
  getSemanticReadiness,
  listSemanticColumns,
  listSemanticDatasources,
  listSemanticMetrics,
  listSemanticRelations,
  listSemanticSchemas,
  listSemanticTableColumns,
  listSemanticTables,
  listBizRoles,
  listColumnPolicies,
  listRoleScopes,
  listRowPolicies,
  setBizRoleMembers,
  updateSemanticMetric,
  updateSemanticRelation,
  updateSemanticTable,
  upsertBizRole,
  upsertColumnPolicy,
  upsertRoleScope,
  upsertRowPolicy,
} from '@/api/semanticController'
import type {
  BizRoleVO,
  ColumnPolicyVO,
  CrawlSummary,
  DatasourceReadiness,
  RoleScopeVO,
  RowPolicyVO,
  SchemaReadiness,
  SemanticColumn,
  SemanticColumnBatchItem,
  SemanticColumnOption,
  SemanticDatasource,
  SemanticMetric,
  SemanticMetricBody,
  SemanticMetricExpression,
  SemanticRelation,
  SemanticSchema,
  SemanticTable,
} from '@/api/semanticController'
import BaseTable from '@/components/BaseTable.vue'
import { formatTime } from '@/utils/time'

const activeTab = ref('metrics')
const crawling = ref(false)

const datasources = ref<SemanticDatasource[]>([])
const datasourceId = ref<number | undefined>()

const metrics = ref<SemanticMetric[]>([])
const metricLoading = ref(false)
// 指标卡 tab 的「选择模式」：必选后指标列表才加载
const metricSchema = ref('')

const tables = ref<SemanticTable[]>([])
const tableLoading = ref(false)
const tableKeyword = ref('')
const schemas = ref<SemanticSchema[]>([])
const schemaFilter = ref('')
// 采集范围：为空表示整库
const crawlSchema = ref('')

const activeTable = ref<SemanticTable | null>(null)
const columnModalOpen = ref(false)
const columnLoading = ref(false)
const columnSaving = ref(false)
// 列编辑行：在接口数据上追加可编辑文本字段，整表一次性保存
const columnRows = ref<Array<SemanticColumn & {
  synonymsText: string
  valueDomainText: string
}>>([])

const relations = ref<SemanticRelation[]>([])
const relationLoading = ref(false)
const relationBatchLoading = ref(false)
// 关系边 tab 的「选择模式」筛选：为空表示全部（起止任一命中即返回）
const relationSchema = ref('')

// ═══════════════ 权限配置 ═══════════════
const policySubTab = ref('bizRoles')
// 权限配置子页的模式筛选（与仓库两级过滤；空=全部模式）
const policySchema = ref<string | undefined>(undefined)
const policyLoading = ref(false)
const policySaving = ref(false)
const bizRoles = ref<BizRoleVO[]>([])
const roleScopes = ref<RoleScopeVO[]>([])
const rowPolicies = ref<RowPolicyVO[]>([])
const columnPolicies = ref<ColumnPolicyVO[]>([])
const activeBizRole = ref<BizRoleVO | null>(null)

// 就绪体检：按当前选择的模式查询，等级只作内部状态映射，不向用户暴露分级术语
const readinessOpen = ref(false)
const readinessLoading = ref(false)
const readinessData = ref<DatasourceReadiness | null>(null)
const readinessStatusLabel = (level: string) =>
  ({ L0: '基础信息待补齐', L1: '可查询明细', L2: '可聚合 / 分组' } as Record<string, string>)[level] || '待评估'
const readinessStatusColor = (level: string) =>
  ({ L0: 'default', L1: 'blue', L2: 'green' } as Record<string, string>)[level] || 'default'
const openReadiness = async () => {
  if (!datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  if (!metricSchema.value) {
    message.warning('请先选择模式')
    return
  }
  readinessOpen.value = true
  readinessLoading.value = true
  try {
    const res = await getSemanticReadiness(datasourceId.value, metricSchema.value)
    const data = unwrap(res, '获取就绪体检失败') as DatasourceReadiness | null
    readinessData.value = data
      ? { ...data, schemas: data.schemas.filter((s) => s.schemaName === metricSchema.value) }
      : null
  } finally {
    readinessLoading.value = false
  }
}

const subjectTypeOptions = [
  { value: 'role', label: '角色' },
  { value: 'user', label: '用户' },
  { value: 'all', label: '全部' },
]
const scopeTypeOptions = [
  { value: 'dept', label: '按值集合(dept)' },
  { value: 'self', label: '仅本人(self)' },
  { value: 'custom', label: '自定义(custom)' },
]
const policyTypeOptions = [
  { value: 'hidden', label: '隐藏' },
  { value: 'masked', label: '脱敏' },
]
const maskRuleOptions = [
  { value: '', label: '默认' },
  { value: 'hash', label: 'hash' },
  { value: 'truncate', label: 'truncate' },
  { value: 'null', label: 'null' },
]

const bizRoleColumns = [
  { title: '编码', dataIndex: 'roleCode', width: 150 },
  { title: '名称', dataIndex: 'roleName', width: 120 },
  { title: '归属模式', dataIndex: 'schemaName', width: 110 },
  { title: '描述', dataIndex: 'description' },
  { title: '状态', dataIndex: 'enabled', width: 90 },
  { title: '操作', dataIndex: 'action', width: 220 },
]
const roleScopeColumns = [
  { title: '主体类型', dataIndex: 'subjectType', width: 100 },
  { title: '主体 ID', dataIndex: 'subjectId', width: 140 },
  { title: '生效数据集', dataIndex: 'datasourceId', width: 110 },
  { title: '维度', dataIndex: 'scopeDim', width: 130 },
  { title: '范围类型', dataIndex: 'scopeType', width: 120 },
  { title: '允许值', dataIndex: 'scopeValues' },
  { title: '状态', dataIndex: 'enabled', width: 90 },
  { title: '操作', dataIndex: 'action', width: 90 },
]
const rowPolicyColumns = [
  { title: '表', dataIndex: 'table', width: 220 },
  { title: '权限维度', dataIndex: 'scopeDim', width: 130 },
  { title: '物理列', dataIndex: 'scopeField', width: 150 },
  { title: '范围类型', dataIndex: 'scopeType', width: 110 },
  { title: '强制', dataIndex: 'required', width: 80 },
  { title: '状态', dataIndex: 'enabled', width: 80 },
  { title: '操作', dataIndex: 'action', width: 80 },
]
const columnPolicyColumns = [
  { title: '列', dataIndex: 'column', width: 280 },
  { title: '策略', dataIndex: 'policyType', width: 100 },
  { title: '脱敏规则', dataIndex: 'maskRule', width: 110 },
  { title: '主体类型', dataIndex: 'subjectType', width: 100 },
  { title: '主体 ID', dataIndex: 'subjectId', width: 140 },
  { title: '状态', dataIndex: 'enabled', width: 80 },
  { title: '操作', dataIndex: 'action', width: 80 },
]

// 各弹窗表单
const bizRoleModalOpen = ref(false)
const memberModalOpen = ref(false)
// 成员穿梭框：左侧候选、右侧已选，均为 { id, userAccount, userName }
const memberColumns = [
  { title: '账号', dataIndex: 'userAccount' },
  { title: '用户名', dataIndex: 'userName' },
]
type MemberItem = { id: string; userAccount: string; userName: string }
const leftUsers = ref<MemberItem[]>([])
const rightUsers = ref<MemberItem[]>([])
const leftSelected = ref<string[]>([])
const rightSelected = ref<string[]>([])
const memberSearch = ref('')
const roleScopeModalOpen = ref(false)
const roleScopeText = ref('')
const rowPolicyModalOpen = ref(false)
const columnPolicyModalOpen = ref(false)
const bizRoleForm = reactive({ id: 0, roleCode: '', roleName: '', schemaName: undefined as string | undefined, description: '', enabled: true })
const roleScopeForm = reactive({ subjectType: 'role', subjectId: '', datasourceId: 0, scopeDim: '', scopeType: 'dept', enabled: true })
const rowPolicyForm = reactive({ tableName: '', schemaName: '', scopeDim: '', scopeField: '', scopeType: 'dept', required: true, enabled: true })
const columnPolicyForm = reactive({ tableName: '', schemaName: '', columnName: '', policyType: 'masked', maskRule: 'hash', subjectType: 'all', subjectId: '', enabled: true })
// 列策略表单的下拉选项：表按 schema 过滤，列按选中表加载
const policyTables = ref<SemanticTable[]>([])
const policyColumns = ref<SemanticColumn[]>([])
const policyTableOptions = computed(() => dedupeOptions(policyTables.value.map((t) => t.name)))
const policyColumnOptions = computed(() => dedupeOptions(policyColumns.value.map((c) => c.name)))
const filterOption = (input: string, option: { value?: string }) =>
  !!option.value && option.value.toLowerCase().includes((input || '').toLowerCase())

const metricModalOpen = ref(false)
const metricSaving = ref(false)
const metricForm = reactive({
  id: 0,
  name: '',
  bizName: '',
  schemaName: '',
  tableName: '',
  grain: '',
  formulaText: '',
  familyId: '',
  discriminator: '',
  confusableWithText: '',
  examplesText: '',
  unit: '',
  outputFormat: '',
  effectiveFrom: '',
  owner: '',
  sourceType: 't1',
  exprField: undefined as string | undefined,
  exprAggregator: 'SUM',
  exprAdditive: true,
  synonymsText: '',
  definition: '',
  defaultFilters: '',
  defaultTimeField: undefined as string | undefined,
  dimensions: [] as string[],
  status: 'draft',
  originalStatus: 'draft',
})

const tableModalOpen = ref(false)
const tableSaving = ref(false)
const tableForm = reactive({
  id: 0,
  label: '',
  comment: '',
  businessDesc: '',
})

const allColumns = ref<SemanticColumnOption[]>([])

// ═══════════════ 选项与映射 ═══════════════

const sourceTypeOptions = [
  { value: 't1', label: '离线预聚合' },
  { value: 'realtime', label: '实时（预留）' },
]

const roleOptions = [
  { value: 'unknown', label: '未标注' },
  { value: 'dimension', label: '维度' },
  { value: 'measure', label: '度量' },
  { value: 'time', label: '时间' },
  { value: 'key', label: '主外键' },
]

const datasourceOptions = computed(() =>
  datasources.value.map((item) => ({ value: item.id, label: item.name })),
)
const roleScopeDsOptions = computed(() => [
  { value: 0, label: '全局（所有数据集）' },
  ...datasourceOptions.value,
])

const schemaOptions = computed(() =>
  schemas.value.map((item) => ({
    value: item.name,
    label: `${item.name}（${item.tableTotal}）`,
  })),
)

const currentDatasource = computed(() =>
  datasources.value.find((item) => item.id === datasourceId.value),
)

// 时间列 / 全部列做提示，重名去重
const timeColumnOptions = computed(() => dedupeOptions(
  allColumns.value.filter((col) => col.role === 'time').map((col) => col.name),
))
const allColumnOptions = computed(() => dedupeOptions(allColumns.value.map((col) => col.name)))
// 度量字段优先列出 role=measure 的列；未标注角色时也允许从全部列中选择
const measureColumnOptions = computed(() => {
  const measures = allColumns.value.filter((col) => col.role === 'measure').map((col) => col.name)
  const rest = allColumns.value.filter((col) => col.role !== 'measure').map((col) => col.name)
  return dedupeOptions([...measures, ...rest])
})
const aggregatorOptions = [
  { value: 'SUM', label: 'SUM 求和' },
  { value: 'COUNT', label: 'COUNT 计数' },
  { value: 'COUNT_DISTINCT', label: 'COUNT_DISTINCT 去重计数' },
  { value: 'AVG', label: 'AVG 平均' },
  { value: 'MAX', label: 'MAX 最大' },
  { value: 'MIN', label: 'MIN 最小' },
]

const dedupeOptions = (names: string[]) =>
  Array.from(new Set(names)).map((name) => ({ value: name, label: name }))

const statusLabel = (status?: string) =>
  ({ draft: '草稿', verified: '已审核', deprecated: '已下架' } as Record<string, string>)[status || ''] || status || '-'

const statusColor = (status?: string) =>
  ({ draft: 'default', verified: 'green', deprecated: 'red' } as Record<string, string>)[status || ''] || 'default'

// ═══════════════ 表格列 ═══════════════

const metricColumns = ref([
  { title: '指标', dataIndex: 'name', width: 180, resizable: true },
  { title: '指标名称', dataIndex: 'bizName', width: 140, ellipsis: true, resizable: true },
  { title: '表名', dataIndex: 'tableName', width: 140, ellipsis: true, resizable: true },
  { title: '指标族', dataIndex: 'familyId', width: 130, ellipsis: true, resizable: true },
  { title: '表达式', dataIndex: 'expression', width: 300, resizable: true },
  { title: '默认时间字段', dataIndex: 'defaultTimeField', width: 180, resizable: true },
  { title: '可下钻维度', dataIndex: 'dimensions', width: 260, resizable: true },
  { title: '状态', dataIndex: 'status', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 220, resizable: true },
])

const tableColumns = ref([
  { title: '表名', dataIndex: 'name', width: 200, resizable: true },
  { title: '表注释', dataIndex: 'comment', width: 200, ellipsis: true, resizable: true },
  { title: '业务描述', dataIndex: 'businessDesc', width: 240, ellipsis: true, resizable: true },
  { title: '已标注列', dataIndex: 'annotated', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 170, resizable: true },
])

const columnColumns = ref([
  { title: '列', dataIndex: 'name', width: 240, resizable: true },
  { title: '角色', dataIndex: 'role', width: 140, resizable: true },
  { title: '默认聚合', dataIndex: 'defaultAgg', width: 130, resizable: true },
  { title: '同义词', dataIndex: 'synonyms', width: 180, resizable: true },
  { title: '值域', dataIndex: 'valueDomain', width: 300, resizable: true },
])

const relationColumns = ref([
  { title: '关系', dataIndex: 'edge', width: 360, resizable: true },
  { title: '关联列', dataIndex: 'columns', width: 240, resizable: true },
  { title: '类型', dataIndex: 'relType', width: 100, resizable: true },
  { title: '置信度', dataIndex: 'confidence', width: 100, resizable: true },
  { title: '已核验', dataIndex: 'verified', width: 100, resizable: true },
])

// ═══════════════ 数据加载 ═══════════════

const unwrap = (res: any, fallback: string) => {
  if (res?.data?.code === 0) return res.data.data
  message.error(res?.data?.message || fallback)
  return null
}

// 写操作只关心是否成功
const isOk = (res: any, fallback: string) => {
  if (res?.data?.code === 0) return true
  message.error(res?.data?.message || fallback)
  return false
}

const refreshAll = async () => {
  await fetchDatasources()
  await loadActiveTab()
}

const fetchDatasources = async () => {
  try {
    const res = await listSemanticDatasources()
    const data = unwrap(res, '获取数据源失败')
    if (!data) return
    // 管理员可见全部仓库，但不预选：表列表需先选仓库再展示
    datasources.value = data
  } catch {
    message.error('获取数据源失败')
  }
}

// 按当前页签加载所需数据：各页签数据互不牵连，避免选一次仓库全量拉四个接口
const loadActiveTab = async () => {
  if (!datasourceId.value) return
  // 四个页签的筛选/下拉都依赖 schema 清单
  await fetchSchemas()
  if (activeTab.value === 'metrics') {
    // 仅一个 schema 时自动选中，免去手动点选
    if (!metricSchema.value && schemas.value.length === 1) {
      metricSchema.value = schemas.value[0].name
    }
    if (metricSchema.value) await fetchMetrics()
  } else if (activeTab.value === 'tables') {
    // 表与列必须选定 Schema 后再查，避免未选模式时展示整库数据
    if (schemaFilter.value) await fetchTables()
  } else if (activeTab.value === 'relations') {
    await fetchRelations()
  } else if (activeTab.value === 'policy') {
    await loadPolicySubTab()
  }
}

// a-tabs 的 change 先于 v-model 更新，必须直接用事件回传的 key
const onPolicySubTabChange = (key: string | number) => loadPolicySubTab(String(key))

// 权限配置子页签按需加载；不传 key 时按当前值加载（用于筛选条件变化）
const loadPolicySubTab = async (key?: string) => {
  const activeKey = key || policySubTab.value
  policyLoading.value = true
  try {
    if (activeKey === 'bizRoles') {
      const res = await listBizRoles({
        datasourceId: datasourceId.value || 0,
        schema: policySchema.value || undefined,
      })
      bizRoles.value = unwrap(res, '获取业务角色失败') || []
    } else if (activeKey === 'roleScopes') {
      const res = await listRoleScopes({
        datasourceId: datasourceId.value || 0,
        schema: policySchema.value || undefined,
      })
      roleScopes.value = unwrap(res, '获取数据范围失败') || []
    } else if (activeKey === 'rowPolicies') {
      const res = await listRowPolicies({
        datasourceId: datasourceId.value || 0,
        schema: policySchema.value || undefined,
      })
      rowPolicies.value = unwrap(res, '获取行策略失败') || []
    } else if (activeKey === 'columnPolicies') {
      const res = await listColumnPolicies({
        datasourceId: datasourceId.value || 0,
        schema: policySchema.value || undefined,
      })
      columnPolicies.value = unwrap(res, '获取列策略失败') || []
    }
  } finally {
    policyLoading.value = false
  }
}

// 切换页签：进入哪页才加载哪页的数据
const handleTabChange = () => {
  loadActiveTab()
}

// 切换仓库时清空旧仓库数据，只加载当前页签所需数据
const handleDatasourceChange = async () => {
  activeTable.value = null
  columnRows.value = []
  metrics.value = []
  tables.value = []
  relations.value = []
  allColumns.value = []
  schemas.value = []
  schemaFilter.value = ''
  metricSchema.value = ''
  relationSchema.value = ''
  crawlSchema.value = ''
  policySchema.value = undefined
  bizRoles.value = []
  roleScopes.value = []
  rowPolicies.value = []
  columnPolicies.value = []
  if (!datasourceId.value) return
  await loadActiveTab()
}

const fetchSchemas = async () => {
  if (!datasourceId.value) return
  const res = await listSemanticSchemas({ datasourceId: datasourceId.value })
  schemas.value = unwrap(res, '获取 schema 失败') || []
}

const fetchMetrics = async () => {
  if (!datasourceId.value || !metricSchema.value) return
  metricLoading.value = true
  try {
    const res = await listSemanticMetrics({
      datasourceId: datasourceId.value,
      schema: metricSchema.value,
    })
    metrics.value = unwrap(res, '获取指标卡失败') || []
  } finally {
    metricLoading.value = false
  }
}

// 指标卡 tab 切换 schema 后重新查列表
const handleMetricSchemaChange = () => {
  if (!metricSchema.value) {
    metrics.value = []
    return
  }
  fetchMetrics()
}

// 表列表：必须先选 schema 才发起查询
const fetchTables = async () => {
  if (!datasourceId.value || !schemaFilter.value) {
    tables.value = []
    return
  }
  tableLoading.value = true
  try {
    const res = await listSemanticTables({
      datasourceId: datasourceId.value,
      keyword: tableKeyword.value,
      schema: schemaFilter.value,
    })
    tables.value = unwrap(res, '获取表列表失败') || []
  } finally {
    tableLoading.value = false
  }
}

// 切换 Schema 后重新查表；清空则回到未选状态
const handleSchemaChange = () => {
  if (!schemaFilter.value) {
    tables.value = []
    return
  }
  fetchTables()
}

// 按关键词/schema 筛选表
const handleSearchTables = () => {
  if (!datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  if (!schemaFilter.value) {
    message.warning('请先选择 Schema')
    return
  }
  fetchTables()
}

// 列选项只在指标弹窗打开时按需拉取，并按所选 schema 过滤，避免整库全量列清单
const fetchAllColumns = async (schema: string) => {
  if (!datasourceId.value) return
  const res = await listSemanticColumns({ datasourceId: datasourceId.value, schema })
  allColumns.value = unwrap(res, '获取列清单失败') || []
}

const fetchRelations = async () => {
  if (!datasourceId.value) return
  relationLoading.value = true
  try {
    const res = await listSemanticRelations({
      datasourceId: datasourceId.value,
      schema: relationSchema.value,
    })
    relations.value = unwrap(res, '获取关系边失败') || []
  } finally {
    relationLoading.value = false
  }
}

// 关系边 tab 切换 schema 后重新查列表
const handleRelationSchemaChange = () => {
  fetchRelations()
}

const loadColumns = async (table: SemanticTable) => {
  activeTable.value = table
  columnModalOpen.value = true
  columnLoading.value = true
  try {
    const res = await listSemanticTableColumns(table.id)
    const data: SemanticColumn[] = unwrap(res, '获取列失败') || []
    columnRows.value = data.map((col) => ({
      ...col,
      defaultAgg: col.defaultAgg || '',
      synonymsText: (col.synonyms || []).join(','),
      valueDomainText: col.valueDomain ? JSON.stringify(col.valueDomain) : '',
    }))
  } finally {
    columnLoading.value = false
  }
}

// ═══════════════ 指标卡 ═══════════════

const openMetricModal = async (record?: SemanticMetric) => {
  // 新建需要先选仓库与模式，编辑已有指标不受限制
  if (!record && (!datasourceId.value || !metricSchema.value)) {
    message.warning('请先选择仓库与模式')
    return
  }
  metricForm.id = record?.id || 0
  metricForm.name = record?.name || ''
  metricForm.bizName = record?.bizName || ''
  metricForm.schemaName = record?.schemaName || metricSchema.value
  metricForm.tableName = record?.tableName || ''
  metricForm.grain = record?.grain || ''
  metricForm.formulaText = record?.formula ? JSON.stringify(record.formula) : ''
  metricForm.familyId = record?.familyId || ''
  metricForm.discriminator = record?.discriminator || ''
  metricForm.confusableWithText = (record?.confusableWith || []).join(',')
  metricForm.examplesText = (record?.examples || []).join(',')
  metricForm.unit = record?.unit || ''
  metricForm.outputFormat = record?.outputFormat || ''
  metricForm.effectiveFrom = record?.effectiveFrom || ''
  metricForm.owner = record?.owner || ''
  metricForm.sourceType = record?.sourceType || 't1'
  metricForm.exprField = record?.expression?.field || undefined
  metricForm.exprAggregator = record?.expression?.aggregator || 'SUM'
  metricForm.exprAdditive = record?.expression?.additive ?? true
  metricForm.synonymsText = (record?.synonyms || []).join(',')
  metricForm.definition = record?.definition || ''
  metricForm.defaultFilters = record?.defaultFilters || ''
  metricForm.defaultTimeField = record?.defaultTimeField || undefined
  metricForm.dimensions = [...(record?.dimensions || [])]
  metricForm.status = record?.status || 'draft'
  metricForm.originalStatus = record?.status || 'draft'
  allColumns.value = []
  metricModalOpen.value = true
  await fetchAllColumns(metricForm.schemaName)
}

// 弹窗内切换模式：时间字段/维度选项跟随 schema 变化
const handleFormSchemaChange = async () => {
  await fetchAllColumns(metricForm.schemaName)
  // 换 schema 后原选项可能不再存在
  if (metricForm.defaultTimeField && !timeColumnOptions.value.some((o) => o.value === metricForm.defaultTimeField)) {
    metricForm.defaultTimeField = undefined
  }
}

const splitList = (text: string) =>
  text.split(',').map((item) => item.trim()).filter(Boolean)

const formatMetricExpression = (expr?: SemanticMetricExpression) =>
  expr ? `${expr.aggregator}(${expr.field})${expr.additive === false ? ' [不可加]' : ''}` : '-'

const saveMetric = async () => {
  if (!datasourceId.value) return
  if (!metricForm.name.trim()) {
    message.warning('指标名必填')
    return
  }
  const hasExpr = !!metricForm.exprField
  const hasFormula = !!metricForm.formulaText.trim()
  if (hasExpr === hasFormula) {
    message.warning('度量定义与派生公式只能填一个')
    return
  }
  let formula: Record<string, unknown> | undefined
  if (hasFormula) {
    try {
      formula = JSON.parse(metricForm.formulaText) as Record<string, unknown>
    } catch {
      message.warning('派生公式不是合法 JSON')
      return
    }
  }
  const effectiveFrom = metricForm.effectiveFrom.trim()
  if (effectiveFrom && !/^\d{4}-\d{2}-\d{2}$/.test(effectiveFrom)) {
    message.warning('生效日格式应为 YYYY-MM-DD')
    return
  }
  if (!metricForm.schemaName) {
    message.warning('请选择模式')
    return
  }
  metricSaving.value = true
  try {
    const body = {
      name: metricForm.name.trim(),
      bizName: metricForm.bizName.trim(),
      schemaName: metricForm.schemaName,
      tableName: metricForm.tableName.trim(),
      grain: metricForm.grain.trim(),
      ...(hasExpr
        ? {
            expression: {
              field: metricForm.exprField as string,
              aggregator: metricForm.exprAggregator,
              additive: metricForm.exprAdditive,
            },
          }
        : { formula }),
      synonyms: splitList(metricForm.synonymsText),
      definition: metricForm.definition,
      defaultFilters: metricForm.defaultFilters,
      defaultTimeField: metricForm.defaultTimeField || '',
      dimensions: metricForm.dimensions,
      familyId: metricForm.familyId.trim(),
      discriminator: metricForm.discriminator.trim(),
      confusableWith: splitList(metricForm.confusableWithText),
      examples: splitList(metricForm.examplesText),
      sourceType: metricForm.sourceType,
      isAdditive: metricForm.exprAdditive,
      unit: metricForm.unit.trim(),
      outputFormat: metricForm.outputFormat.trim(),
      effectiveFrom: effectiveFrom || null,
      owner: metricForm.owner.trim(),
      // 编辑已审核指标会改变口径定义，自动退回草稿；下架指标保持下架，需显式恢复
      status: metricForm.originalStatus === 'verified' ? 'draft' : metricForm.status,
    }
    const res = metricForm.id
      ? await updateSemanticMetric(metricForm.id, body)
      : await createSemanticMetric({ ...body, datasourceId: datasourceId.value })
    if (!isOk(res, '保存指标卡失败')) return
    message.success(metricForm.originalStatus === 'verified' ? '已保存并退回草稿，请重新审核' : '已保存')
    metricModalOpen.value = false
    await fetchMetrics()
  } finally {
    metricSaving.value = false
  }
}

// 状态流转由列表按钮控制；更新接口按全量 body 覆盖，故原样回传其余字段
const buildMetricStatusBody = (record: SemanticMetric, status: string): SemanticMetricBody => ({
  name: record.name,
  bizName: record.bizName || '',
  schemaName: record.schemaName,
  tableName: record.tableName || '',
  grain: record.grain || '',
  expression: record.expression || null,
  formula: record.formula || null,
  synonyms: record.synonyms || [],
  definition: record.definition || '',
  defaultFilters: record.defaultFilters || '',
  defaultTimeField: record.defaultTimeField || '',
  dimensions: record.dimensions || [],
  familyId: record.familyId || '',
  discriminator: record.discriminator || '',
  confusableWith: record.confusableWith || [],
  examples: record.examples || [],
  sourceType: record.sourceType || 'base',
  isAdditive: record.isAdditive ?? true,
  unit: record.unit || '',
  outputFormat: record.outputFormat || '',
  effectiveFrom: record.effectiveFrom || null,
  owner: record.owner || '',
  status,
})

const setMetricStatus = async (record: SemanticMetric, status: string) => {
  metricSaving.value = true
  try {
    const res = await updateSemanticMetric(record.id, buildMetricStatusBody(record, status))
    if (!isOk(res, '更新指标状态失败')) return
    const label = ({ verified: '已审核通过', draft: '已退回草稿', deprecated: '已下架' } as Record<string, string>)[status] || '状态已更新'
    message.success(label)
    await fetchMetrics()
  } finally {
    metricSaving.value = false
  }
}

// ═══════════════ 表与列 ═══════════════

const openTableModal = (record: SemanticTable) => {
  tableForm.id = record.id
  tableForm.label = `${record.schemaName}.${record.name}`
  tableForm.comment = record.comment || ''
  tableForm.businessDesc = record.businessDesc || ''
  tableModalOpen.value = true
}

const saveTable = async () => {
  tableSaving.value = true
  try {
    // 表语义只有管理员能改，保存即生效（后端自动置为 verified），无需二次审核
    const res = await updateSemanticTable(tableForm.id, {
      comment: tableForm.comment,
      businessDesc: tableForm.businessDesc,
    })
    if (!isOk(res, '保存表信息失败')) return
    message.success('已保存')
    tableModalOpen.value = false
    await fetchTables()
    if (activeTable.value?.id === tableForm.id) {
      activeTable.value = {
        ...activeTable.value,
        comment: tableForm.comment,
        businessDesc: tableForm.businessDesc,
      }
    }
  } finally {
    tableSaving.value = false
  }
}

const saveAllColumns = async () => {
  if (!columnRows.value.length) return
  const items: SemanticColumnBatchItem[] = []
  for (const row of columnRows.value) {
    let valueDomain: unknown = null
    const raw = row.valueDomainText.trim()
    if (raw) {
      try {
        valueDomain = JSON.parse(raw)
      } catch {
        message.error(`列 ${row.name} 的值域不是合法 JSON`)
        return
      }
    }
    items.push({
      id: row.id,
      role: row.role,
      defaultAgg: row.defaultAgg || '',
      synonyms: splitList(row.synonymsText),
      valueDomain,
    })
  }
  columnSaving.value = true
  try {
    const res = await batchUpdateSemanticColumns(items)
    if (!isOk(res, '保存列标注失败')) return
    message.success(`已保存 ${items.length} 列标注`)
    columnModalOpen.value = false
    // 列角色影响指标表单的时间列/维度选项，表列表的标注进度也要刷新
    await fetchTables()
  } finally {
    columnSaving.value = false
  }
}

// ═══════════════ 关系边 / 采集 ═══════════════

const toggleRelation = async (record: SemanticRelation, checked: unknown) => {
  const res = await updateSemanticRelation(record.id, Boolean(checked))
  if (!isOk(res, '更新关系边失败')) return
  record.verified = Boolean(checked)
}

// 批量核验：整库翻转（后端按 datasourceId 限定；当前 schema 筛选只影响展示，不做部分更新）
const batchToggleRelations = async (verified: boolean) => {
  if (!datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  relationBatchLoading.value = true
  try {
    const res = await batchUpdateSemanticRelations({
      datasourceId: datasourceId.value,
      verified,
    })
    const count = unwrap(res, '批量更新关系边失败') as number | null
    if (count === null) return
    relations.value.forEach((r) => {
      r.verified = verified
    })
    message.success(`已${verified ? '核验' : '取消'} ${count} 条关系边`)
  } finally {
    relationBatchLoading.value = false
  }
}

const handleCrawl = async () => {
  if (!currentDatasource.value) {
    message.warning('请先选择仓库')
    return
  }
  crawling.value = true
  try {
    const res = await crawlSemanticDatasource({
      datasource: currentDatasource.value.name,
      // 选择模式为空时采集该库登记的全部模式
      schema: crawlSchema.value,
    })
    const data = unwrap(res, '采集失败') as CrawlSummary | null
    if (!data) return
    message.success(`采集完成：${data.schemas} schema / ${data.tables} 表 / ${data.columns} 列 / ${data.fkRelations} 关系`)
    await refreshAll()
  } finally {
    crawling.value = false
  }
}

// ═══════════════ 权限配置操作 ═══════════════

const openBizRoleModal = (record?: BizRoleVO) => {
  bizRoleForm.id = record?.id || 0
  bizRoleForm.roleCode = record?.roleCode || ''
  bizRoleForm.roleName = record?.roleName || ''
  bizRoleForm.schemaName = record?.schemaName || policySchema.value || undefined
  bizRoleForm.description = record?.description || ''
  bizRoleForm.enabled = record?.enabled ?? true
  bizRoleModalOpen.value = true
}

const saveBizRole = async () => {
  if (!datasourceId.value || !bizRoleForm.roleCode.trim() || !bizRoleForm.roleName.trim()) {
    message.warning('角色编码与名称必填')
    return
  }
  policySaving.value = true
  try {
    const res = await upsertBizRole({
      datasourceId: datasourceId.value,
      roleCode: bizRoleForm.roleCode.trim(),
      roleName: bizRoleForm.roleName.trim(),
      schemaName: bizRoleForm.schemaName || '',
      description: bizRoleForm.description,
      enabled: bizRoleForm.enabled,
    })
    if (!isOk(res, '保存业务角色失败')) return
    bizRoleModalOpen.value = false
    message.success('已保存')
    await loadPolicySubTab()
  } finally {
    policySaving.value = false
  }
}

// 停用/启用：用 upsert 覆盖同编码角色，仅翻转 enabled（保留范围与成员，不物理删除）
const toggleBizRoleEnabled = async (record: BizRoleVO) => {
  policySaving.value = true
  try {
    const res = await upsertBizRole({
      datasourceId: record.datasourceId,
      roleCode: record.roleCode,
      roleName: record.roleName,
      schemaName: record.schemaName || '',
      description: record.description || '',
      enabled: !record.enabled,
    })
    if (isOk(res, record.enabled ? '停用角色失败' : '启用角色失败')) {
      message.success(record.enabled ? '已停用' : '已启用')
      await loadPolicySubTab()
    }
  } finally {
    policySaving.value = false
  }
}

// 拉取候选用户（排除已在右侧的），参考 RoleManagePage 的 listUserVoByPage 用法
const fetchMemberCandidates = async () => {
  const keyword = memberSearch.value?.trim()
  const res = await listUserVoByPage({
    pageNum: 1,
    pageSize: 200,
    userAccount: keyword || undefined,
    userName: keyword || undefined,
  } as API.UserQueryRequest)
  if (res.data?.code === 0 && res.data.data) {
    const rightIds = new Set(rightUsers.value.map((u) => u.id))
    leftUsers.value = (res.data.data.records ?? [])
      .filter((u) => !rightIds.has(u.id))
      .map((u) => ({ id: u.id, userAccount: u.userAccount || '', userName: u.userName || '' }))
    leftSelected.value = []
  } else {
    message.error('获取候选用户失败：' + (res.data?.message || ''))
  }
}

const openMemberModal = async (record: BizRoleVO) => {
  activeBizRole.value = record
  memberSearch.value = ''
  leftSelected.value = []
  rightSelected.value = []
  const res = await getBizRoleMembers(record.id)
  const data = (unwrap(res, '获取成员失败') as string[] | null) || []
  // 已有成员按 id 构造右侧；展示信息在候选拉取时如命中会被排除，这里先用 id 占位
  rightUsers.value = data.map((id) => ({ id, userAccount: id, userName: '' }))
  memberModalOpen.value = true
  await fetchMemberCandidates()
  // 用候选里命中的账号信息补全右侧展示
  const all = [...leftUsers.value, ...rightUsers.value]
  rightUsers.value = rightUsers.value.map(
    (u) => all.find((x) => x.id === u.id && x.userName) || u,
  )
  const rightIds = new Set(rightUsers.value.map((u) => u.id))
  leftUsers.value = leftUsers.value.filter((u) => !rightIds.has(u.id))
}

const onLeftSelect = (keys: unknown) => { leftSelected.value = (keys as string[]).map(String) }
const onRightSelect = (keys: unknown) => { rightSelected.value = (keys as string[]).map(String) }

const moveMembersRight = () => {
  const moving = leftUsers.value.filter((u) => leftSelected.value.includes(u.id))
  rightUsers.value = [...rightUsers.value, ...moving]
  leftUsers.value = leftUsers.value.filter((u) => !leftSelected.value.includes(u.id))
  leftSelected.value = []
}

const moveMembersLeft = () => {
  const moving = rightUsers.value.filter((u) => rightSelected.value.includes(u.id))
  rightUsers.value = rightUsers.value.filter((u) => !rightSelected.value.includes(u.id))
  leftUsers.value = [...leftUsers.value, ...moving]
  rightSelected.value = []
}

const saveMembers = async () => {
  if (!activeBizRole.value) return
  policySaving.value = true
  try {
    const userIds = rightUsers.value.map((u) => u.id).filter(Boolean)
    const res = await setBizRoleMembers(activeBizRole.value.id, { userIds })
    if (!isOk(res, '保存成员失败')) return
    memberModalOpen.value = false
    message.success(`已设置 ${userIds.length} 名成员`)
    await loadPolicySubTab()
  } finally {
    policySaving.value = false
  }
}

const openRoleScopeModal = () => {
  roleScopeForm.subjectType = 'role'
  roleScopeForm.subjectId = ''
  roleScopeForm.datasourceId = datasourceId.value || 0
  roleScopeForm.scopeDim = ''
  roleScopeForm.scopeType = 'dept'
  roleScopeForm.enabled = true
  roleScopeText.value = ''
  roleScopeModalOpen.value = true
}

const saveRoleScope = async () => {
  if (!roleScopeForm.scopeDim.trim()) {
    message.warning('维度 scopeDim 必填')
    return
  }
  policySaving.value = true
  try {
    const res = await upsertRoleScope({
      subjectType: roleScopeForm.subjectType,
      subjectId: roleScopeForm.subjectId.trim(),
      datasourceId: roleScopeForm.datasourceId || 0,
      scopeDim: roleScopeForm.scopeDim.trim(),
      scopeType: roleScopeForm.scopeType,
      scopeValues: roleScopeText.value.split('\n').map((s) => s.trim()).filter(Boolean),
      enabled: roleScopeForm.enabled,
    })
    if (!isOk(res, '保存数据范围失败')) return
    roleScopeModalOpen.value = false
    message.success('已保存')
    await loadPolicySubTab()
  } finally {
    policySaving.value = false
  }
}

const removeRoleScope = async (record: RoleScopeVO) => {
  const res = await deleteRoleScope({
    subjectType: record.subjectType,
    subjectId: record.subjectId,
    scopeDim: record.scopeDim,
  })
  if (isOk(res, '删除数据范围失败')) {
    message.success('已删除')
    await loadPolicySubTab()
  }
}

const openRowPolicyModal = () => {
  rowPolicyForm.tableName = ''
  rowPolicyForm.schemaName = policySchema.value || (activeTab.value === 'policy' && schemas.value.length === 1 ? schemas.value[0].name : '')
  rowPolicyForm.scopeDim = ''
  rowPolicyForm.scopeField = ''
  rowPolicyForm.scopeType = 'dept'
  rowPolicyForm.required = true
  rowPolicyForm.enabled = true
  rowPolicyModalOpen.value = true
}

const saveRowPolicy = async () => {
  if (!datasourceId.value || !rowPolicyForm.tableName.trim() || !rowPolicyForm.scopeDim.trim() || !rowPolicyForm.scopeField.trim()) {
    message.warning('表、权限维度与物理列必填')
    return
  }
  policySaving.value = true
  try {
    const res = await upsertRowPolicy({
      datasourceId: datasourceId.value,
      schemaName: rowPolicyForm.schemaName.trim(),
      tableName: rowPolicyForm.tableName.trim(),
      scopeDim: rowPolicyForm.scopeDim.trim(),
      scopeField: rowPolicyForm.scopeField.trim(),
      scopeType: rowPolicyForm.scopeType,
      required: rowPolicyForm.required,
      enabled: rowPolicyForm.enabled,
    })
    if (!isOk(res, '保存行策略失败')) return
    rowPolicyModalOpen.value = false
    message.success('已保存')
    await loadPolicySubTab()
  } finally {
    policySaving.value = false
  }
}

const removeRowPolicy = async (record: RowPolicyVO) => {
  const res = await deleteRowPolicy({
    datasourceId: record.datasourceId,
    schemaName: record.schemaName,
    tableName: record.tableName,
    scopeDim: record.scopeDim,
  })
  if (isOk(res, '删除行策略失败')) {
    message.success('已删除')
    await loadPolicySubTab()
  }
}

// schema/表变化：联动加载该模式下的表、该表下的列（模糊匹配下拉）
const onColumnPolicySchemaChange = async () => {
  columnPolicyForm.tableName = ''
  columnPolicyForm.columnName = ''
  policyColumns.value = []
  policyTables.value = []
  if (!datasourceId.value || !columnPolicyForm.schemaName) return
  const res = await listSemanticTables({ datasourceId: datasourceId.value, schema: columnPolicyForm.schemaName })
  policyTables.value = unwrap(res, '获取表列表失败') || []
}

const onColumnPolicyTableChange = async () => {
  columnPolicyForm.columnName = ''
  policyColumns.value = []
  const table = policyTables.value.find((t) => t.name === columnPolicyForm.tableName)
  if (!table) return
  const res = await listSemanticTableColumns(table.id)
  policyColumns.value = unwrap(res, '获取列失败') || []
}

const openColumnPolicyModal = async () => {
  columnPolicyForm.tableName = ''
  columnPolicyForm.schemaName = policySchema.value || (activeTab.value === 'policy' && schemas.value.length === 1 ? schemas.value[0].name : '')
  columnPolicyForm.columnName = ''
  columnPolicyForm.policyType = 'masked'
  columnPolicyForm.maskRule = 'hash'
  columnPolicyForm.subjectType = 'all'
  columnPolicyForm.subjectId = ''
  columnPolicyForm.enabled = true
  policyTables.value = []
  policyColumns.value = []
  columnPolicyModalOpen.value = true
  if (columnPolicyForm.schemaName) await onColumnPolicySchemaChange()
}

const saveColumnPolicy = async () => {
  if (!datasourceId.value || !columnPolicyForm.tableName.trim() || !columnPolicyForm.columnName.trim()) {
    message.warning('表与列名必填')
    return
  }
  policySaving.value = true
  try {
    const res = await upsertColumnPolicy({
      datasourceId: datasourceId.value,
      schemaName: columnPolicyForm.schemaName.trim(),
      tableName: columnPolicyForm.tableName.trim(),
      columnName: columnPolicyForm.columnName.trim(),
      policyType: columnPolicyForm.policyType,
      maskRule: columnPolicyForm.policyType === 'masked' ? columnPolicyForm.maskRule : '',
      subjectType: columnPolicyForm.subjectType,
      subjectId: columnPolicyForm.subjectId.trim(),
      enabled: columnPolicyForm.enabled,
    })
    if (!isOk(res, '保存列策略失败')) return
    columnPolicyModalOpen.value = false
    message.success('已保存')
    await loadPolicySubTab()
  } finally {
    policySaving.value = false
  }
}

const removeColumnPolicy = async (record: ColumnPolicyVO) => {
  const res = await deleteColumnPolicy({
    datasourceId: record.datasourceId,
    schemaName: record.schemaName,
    tableName: record.tableName,
    columnName: record.columnName,
    subjectType: record.subjectType,
    subjectId: record.subjectId,
  })
  if (isOk(res, '删除列策略失败')) {
    message.success('已删除')
    await loadPolicySubTab()
  }
}

onMounted(refreshAll)
</script>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

/* 筛选框前的中文标签 */
.filter-label {
  font-size: 13px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.crawl-meta {
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.crawl-time {
  color: var(--text-primary);
  font-weight: 500;
}

.crawl-desc {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.9;
}

.crawl-desc p {
  margin: 0;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}

.ellipsis {
  display: inline-block;
  max-width: 360px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}

.tiny {
  font-size: 11px;
}

.additive-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
}

.field-hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--color-text-3, #86909c);
}

/* ── 成员穿梭框 ── */
.transfer {
  display: flex;
  gap: 16px;
  align-items: stretch;
}
.transfer-panel {
  flex: 1;
  min-width: 0;
  border: 1px solid #f0f0f0;
  border-radius: 6px;
  overflow: hidden;
}
.panel-header {
  display: flex;
  justify-content: space-between;
  padding: 8px 12px;
  background: #fafafa;
  font-weight: 600;
}
.panel-count {
  color: #999;
  font-weight: normal;
}
.member-search {
  margin: 8px 8px 0;
  width: calc(100% - 16px);
}
.panel-body {
  padding: 8px;
}
.panel-body--offset {
  padding-top: 48px;
}
.transfer-actions {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
}
.member-hint {
  margin-top: 12px;
}

/* ── 就绪体检 ── */
.readiness-summary {
  margin: 8px 0 16px;
  font-size: 14px;
}
.readiness-checks {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 10px;
}
.readiness-check .ok {
  color: #52c41a;
  margin-right: 8px;
}
.readiness-check .fail {
  color: #ff4d4f;
  margin-right: 8px;
}
.readiness-gaps {
  font-size: 13px;
  color: var(--text-secondary);
}
.readiness-gaps ul {
  margin: 4px 0 0;
  padding-left: 20px;
}
.readiness-ok {
  color: #52c41a;
  font-size: 13px;
}
</style>
