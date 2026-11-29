-- =============================================================================
-- 汽车租赁 · 种子层造数脚本（覆盖全部业务场景）
-- 执行方式：psql -f seed_car_biz_data.sql
-- ID 分段：业务表 < 10000，结算/流水 < 100000；扩展层从高位段开始
-- 时间锚点：统一固定为 2026-11-28 10:00:00（DATE 列用 2026-11-28），可使用变量固定
-- 说明：禁止再使用 now() / current_date，否则题集 expected_result 会随导入时间漂移
-- 现在还是在使用函数，后续批量数据再插入要考虑这个问题，题集里面是固定时间了的
-- =============================================================================

SET search_path TO car_biz, public;

BEGIN;

-- 0. 禁用循环外键，清理种子段
ALTER TABLE service_staff DROP CONSTRAINT IF EXISTS fk_staff_branch;
ALTER TABLE branch_info   DROP CONSTRAINT IF EXISTS fk_branch_manager;

DELETE FROM payment_record     WHERE payment_id          < 100000;
DELETE FROM settlement_bill    WHERE bill_id             < 100000;
DELETE FROM insurance_record   WHERE record_id           < 100000;
DELETE FROM maintenance_order  WHERE maintenance_id      < 100000;
DELETE FROM vehicle_disposal   WHERE disposal_id         < 100000;
DELETE FROM purchase_record    WHERE purchase_id         < 100000;
DELETE FROM sales_order        WHERE sales_order_id      < 100000;
DELETE FROM finance_repay_plan WHERE plan_id             < 100000;
DELETE FROM finance_contract   WHERE finance_contract_id < 100000;
DELETE FROM finance_product    WHERE product_id          < 100000;
DELETE FROM rent_order         WHERE order_id            < 100000;
DELETE FROM customer_info      WHERE customer_id         < 100000;
DELETE FROM vehicle_stock      WHERE stock_id            < 100000;
DELETE FROM car_info           WHERE car_id              < 100000;
DELETE FROM service_staff      WHERE staff_id            < 100000;
DELETE FROM branch_info        WHERE branch_id           < 100000;
DELETE FROM supplier           WHERE supplier_id         < 100000;
DELETE FROM address_info       WHERE address_id          < 100000;
DELETE FROM city_info          WHERE city_id             < 100000;
DELETE FROM country_info       WHERE country_id          < 100000;

-- 1. 基础维表
INSERT INTO country_info (country_id, country) VALUES
(1,'中国'),(2,'美国'),(3,'德国');

INSERT INTO city_info (city_id, city, country_id) VALUES
(1,'北京',1),(2,'上海',1),(3,'广州',1),(4,'深圳',1),
(5,'成都',1),(6,'杭州',1),(7,'武汉',1),(8,'西安',1);

INSERT INTO address_info (address_id,address,address2,district,city_id,postal_code,phone) VALUES
(1,'朝阳区建国路88号','A座1层','朝阳区',1,'100022','010-88880001'),
(2,'浦东新区陆家嘴环路100号',NULL,'浦东新区',2,'200120','021-58880001'),
(3,'天河区天河路208号',NULL,'天河区',3,'510620','020-38880001'),
(4,'南山区科技园南区1号','B栋2层','南山区',4,'518057','0755-26880001'),
(5,'武侯区人民南路四段1号',NULL,'武侯区',5,'610041','028-85880001'),
(6,'西湖区文一西路1号',NULL,'西湖区',6,'310012','0571-88880001'),
(7,'江汉区解放大道1号',NULL,'江汉区',7,'430022','027-82880001'),
(8,'雁塔区科技路1号',NULL,'雁塔区',8,'710065','029-88880001'),
(9,'朝阳区望京路10号',NULL,'朝阳区',1,'100102','13800000001'),
(10,'浦东新区张江路20号',NULL,'浦东新区',2,'201203','13800000002'),
(11,'天河区体育西路30号',NULL,'天河区',3,'510630','13800000003'),
(12,'南山区后海路40号',NULL,'南山区',4,'518054','13800000004'),
(13,'武侯区天府大道50号',NULL,'武侯区',5,'610042','13800000005'),
(14,'西湖区教工路60号',NULL,'西湖区',6,'310013','13800000006'),
(15,'江汉区新华路70号',NULL,'江汉区',7,'430023','13800000007'),
(16,'雁塔区高新路80号',NULL,'雁塔区',8,'710066','13800000008'),
(17,'朝阳区双井路90号',NULL,'朝阳区',1,'100103','13800000009'),
(18,'浦东新区世纪大道100号',NULL,'浦东新区',2,'201204','13800000010'),
(19,'天河区华夏路110号',NULL,'天河区',3,'510631','13800000011'),
(20,'南山区前海路120号',NULL,'南山区',4,'518055','13800000012'),
(21,'朝阳区三里屯路130号',NULL,'朝阳区',1,'100104','13900000001'),
(22,'浦东新区世纪公园路140号',NULL,'浦东新区',2,'201205','13900000002'),
(23,'天河区珠江新城路150号',NULL,'天河区',3,'510632','13900000003'),
(24,'南山区粤海路160号',NULL,'南山区',4,'518056','13900000004'),
(25,'武侯区天府三街170号',NULL,'武侯区',5,'610043','13900000005'),
(26,'西湖区文二路180号',NULL,'西湖区',6,'310014','13900000006'),
(27,'江汉区解放大道190号',NULL,'江汉区',7,'430024','13900000007'),
(28,'雁塔区科技二路200号',NULL,'雁塔区',8,'710067','13900000008'),
(29,'朝阳区客户路1号',NULL,'朝阳区',1,'100105','13600000001'),
(30,'浦东新区客户路2号',NULL,'浦东新区',2,'201206','13600000002'),
(31,'天河区客户路3号',NULL,'天河区',3,'510633','13600000003'),
(32,'南山区客户路4号',NULL,'南山区',4,'518057','13600000004'),
(33,'武侯区客户路5号',NULL,'武侯区',5,'610044','13600000005'),
(34,'西湖区客户路6号',NULL,'西湖区',6,'310015','13600000006'),
(35,'江汉区客户路7号',NULL,'江汉区',7,'430025','13600000007'),
(36,'雁塔区客户路8号',NULL,'雁塔区',8,'710068','13600000008'),
(37,'朝阳区客户路9号',NULL,'朝阳区',1,'100106','13600000009'),
(38,'浦东新区客户路10号',NULL,'浦东新区',2,'201207','13600000010'),
(39,'天河区客户路11号',NULL,'天河区',3,'510634','13600000011'),
(40,'南山区客户路12号',NULL,'南山区',4,'518058','13600000012');

INSERT INTO supplier (supplier_id,supplier_name,contact_name,supplier_type) VALUES
(1,'车源甲','联系人1','车源方'),(2,'维修厂甲','联系人2','维修厂'),(3,'维修厂乙','联系人3','维修厂'),
(4,'保险公司甲','联系人4','保险公司'),(5,'保险公司乙','联系人5','保险公司'),
(6,'拍卖商甲','联系人6','拍卖商'),(7,'物流商甲','联系人7','物流商'),
(8,'车源乙','联系人8','车源方'),(9,'车源丙','联系人9','车源方'),(10,'其他服务商','联系人10','其他');

-- 2. 门店与员工（先占位，后回填店长）
INSERT INTO branch_info (branch_id,manager_staff_id,address_id,branch_type) VALUES
(1,1,1,'综合'),(2,1,2,'租赁'),(3,1,3,'租赁'),(4,1,4,'销售'),
(5,1,5,'销售'),(6,1,6,'综合'),(7,1,7,'维修'),(8,1,8,'租赁');

INSERT INTO service_staff (staff_id,first_name,last_name,address_id,email,branch_id,is_active,job_type) VALUES
(1,'张','伟',9,'z1@x.com',1,true,'店长'),(2,'李','娜',10,'l2@x.com',2,true,'店长'),
(3,'王','芳',11,'w3@x.com',3,true,'店长'),(4,'刘','洋',12,'l4@x.com',4,true,'店长'),
(5,'陈','静',13,'c5@x.com',5,true,'店长'),(6,'杨','磊',14,'y6@x.com',6,true,'店长'),
(7,'赵','敏',15,'z7@x.com',7,true,'店长'),(8,'黄','强',16,'h8@x.com',8,true,'店长'),
(9,'周','杰',17,'z9@x.com',1,true,'租赁顾问'),(10,'吴','丽',18,'w10@x.com',1,true,'财务'),
(11,'徐','鹏',19,'x11@x.com',2,true,'租赁顾问'),(12,'孙','悦',20,'s12@x.com',2,true,'租赁顾问'),
(13,'马','超',21,'m13@x.com',3,true,'租赁顾问'),(14,'朱','婷',22,'z14@x.com',4,true,'销售顾问'),
(15,'胡','军',23,'h15@x.com',5,true,'销售顾问'),(16,'郭','雪',24,'g16@x.com',6,true,'销售顾问'),
(17,'何','平',25,'h17@x.com',7,true,'维修接待'),(18,'高','峰',26,'g18@x.com',8,true,'租赁顾问'),
(19,'林','娜',27,'l19@x.com',8,true,'财务'),(20,'罗','成',28,'l20@x.com',1,true,'其他');

UPDATE branch_info SET manager_staff_id = CASE branch_id WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 3 THEN 3 WHEN 4 THEN 4 WHEN 5 THEN 5 WHEN 6 THEN 6 WHEN 7 THEN 7 WHEN 8 THEN 8 END;

-- 3. 车辆与库存
INSERT INTO car_info (car_id,car_vin,brand,series,model,model_year,config,color,energy_type,seat_count,guide_price,car_desc,manufacture_year,max_rent_days,day_rent_price,mileage,car_value,car_grade,supplier_id,ownership_type,is_rentable,is_sellable,extra_option)
SELECT gs,
 'VIN'||lpad(gs::text,17,'0'),
 CASE (gs-1)%5 WHEN 0 THEN '大众' WHEN 1 THEN '丰田' WHEN 2 THEN '比亚迪' WHEN 3 THEN '宝马' ELSE '特斯拉' END,
 CASE (gs-1)%5 WHEN 0 THEN '朗逸' WHEN 1 THEN '凯美瑞' WHEN 2 THEN '汉' WHEN 3 THEN '3系' ELSE 'Model3' END,
 '车型'||gs,
 2018+(gs%6),
 '配置'||gs,
 CASE (gs-1)%4 WHEN 0 THEN '白' WHEN 1 THEN '黑' WHEN 2 THEN '银' ELSE '蓝' END,
 CASE (gs-1)%5 WHEN 0 THEN '汽油' WHEN 1 THEN '柴油' WHEN 2 THEN '纯电' WHEN 3 THEN '插电混动' ELSE '油电混动' END,
 CASE WHEN (gs-1)%5 IN (3,4) THEN 5 ELSE 5 END,
 100000+gs*1000,
 '车辆描述'||gs,
 2018+(gs%6),
 CASE WHEN gs%10=0 THEN 0 ELSE 3+gs%10 END,
 100+(gs%20)*20,
 gs*1000,
 50000+gs*2000,
 CASE (gs-1)%5 WHEN 0 THEN '经济型' WHEN 1 THEN '舒适型' WHEN 2 THEN '商务型' WHEN 3 THEN 'SUV' ELSE '豪华型' END,
 1+(gs%10),
 CASE WHEN gs<=5 THEN '自有' WHEN gs<=10 THEN '融资租赁' WHEN gs<=15 THEN '厂商寄售' ELSE '自有' END,
 CASE WHEN gs<=5 THEN true WHEN gs<=10 THEN true WHEN gs<=15 THEN true ELSE true END,
 CASE WHEN gs<=5 THEN false WHEN gs<=10 THEN true ELSE true END,
 ARRAY['GPS']
FROM generate_series(1,60) gs;

INSERT INTO vehicle_stock (stock_id,car_id,branch_id,stock_status,is_rent_listed,is_sale_listed,lock_biz_type,lock_biz_id,sale_list_price,rent_day_price_snapshot,stock_in_time,list_time,is_valid)
SELECT gs, gs, 1+(gs%8),
 CASE WHEN gs<=10 THEN '可用' WHEN gs<=15 THEN '可用' WHEN gs<=20 THEN '已租' WHEN gs<=25 THEN '锁定' WHEN gs<=30 THEN '维修中' WHEN gs<=35 THEN '处置中' WHEN gs<=40 THEN '已售' ELSE '可用' END,
 CASE WHEN gs<=10 THEN true WHEN gs<=15 THEN true WHEN gs<=20 THEN false WHEN gs<=25 THEN false WHEN gs<=30 THEN false WHEN gs<=35 THEN false WHEN gs<=40 THEN false ELSE true END,
 CASE WHEN gs<=5  THEN false
     WHEN gs<=10 THEN true
     WHEN gs<=15 THEN false
     WHEN gs<=20 THEN true
     WHEN gs<=25 THEN true
     WHEN gs<=30 THEN false
     WHEN gs<=35 THEN false
     WHEN gs<=40 THEN false
     ELSE true END,
 CASE WHEN gs<=20 THEN NULL WHEN gs<=25 THEN '销售订单' WHEN gs<=30 THEN '维修工单' WHEN gs<=35 THEN '处置单' ELSE NULL END,
 CASE WHEN gs<=20 THEN NULL WHEN gs<=25 THEN gs-20 ELSE NULL END,
 CASE WHEN gs<=10 THEN 80000+gs*1000 WHEN gs<=25 THEN 70000+gs*1000 ELSE NULL END,
 CASE WHEN gs<=20 THEN 200+gs ELSE NULL END,
 now()-interval '100 days',
 now()-interval '90 days',
 true
FROM generate_series(1,60) gs;

-- 4. 客户与产品
INSERT INTO customer_info (customer_id,customer_type,first_name,last_name,company_name,id_type,id_no,email,address_id,reg_branch_id,is_account_valid,register_time,customer_level,source_channel,active_tag)
SELECT gs,
 CASE WHEN gs<=30 THEN '个人' ELSE '企业' END,
 CASE WHEN gs<=30 THEN '名'||gs ELSE NULL END,
 CASE WHEN gs<=30 THEN '姓'||gs ELSE NULL END,
 CASE WHEN gs>30 THEN '企业'||gs ELSE NULL END,
 CASE WHEN gs<=30 THEN '身份证' ELSE '统一社会信用代码' END,
 'ID'||lpad(gs::text,10,'0'),
 'user'||gs||'@example.com',
 29+((gs-1)%12),
 1+(gs%8),
 true,
 current_date-(gs*10),
 CASE WHEN gs%5=0 THEN 'VIP' WHEN gs%3=0 THEN '金卡' ELSE '普通' END,
 CASE (gs-1)%4 WHEN 0 THEN '门店' WHEN 1 THEN '线上' WHEN 2 THEN '渠道合作' ELSE '转介绍' END,
 CASE WHEN gs%3=0 THEN 1 ELSE 0 END
FROM generate_series(1,40) gs;

INSERT INTO finance_product (product_id,product_name,down_payment_ratio,term_months,interest_rate,balloon_ratio,applicable_car_grade,status) VALUES
(1,'标准12期',20.00,12,5.2500,0.00,'经济型,舒适型','启用'),
(2,'标准24期',30.00,24,4.9000,10.00,'舒适型,商务型','启用'),
(3,'低首付36期',10.00,36,6.0000,0.00,'经济型','启用'),
(4,'豪华24期',40.00,24,4.5000,20.00,'豪华型','启用'),
(5,'SUV36期',25.00,36,5.5000,15.00,'SUV','启用'),
(6,'停用产品',20.00,12,5.0000,0.00,'经济型','停用');

-- 5. 租赁订单
INSERT INTO rent_order (order_id,rent_start_time,stock_id,customer_id,rent_end_time,service_staff_id,pickup_branch_id,return_branch_id,order_status,rent_type,rent_day_price_snapshot,deposit_amount,contract_no)
SELECT gs,
 now()-((gs*2)||' days')::interval,
 1+((gs-1)%60),
 1+((gs-1)%40),
 CASE WHEN gs%10 IN (1,2,3) THEN now()-((gs*2-1)||' days')::interval
      WHEN gs%10=4 THEN NULL
      WHEN gs%10=5 THEN NULL
      WHEN gs%10=6 THEN NULL
      ELSE now()-((gs*2-1)||' days')::interval END,
 1+((gs-1)%20),
 1+((gs-1)%8),
 CASE WHEN gs%7=0 THEN 1+(((gs-1)%8+1)%8) ELSE 1+((gs-1)%8) END,
 CASE WHEN gs%10 IN (1,2,3) THEN '已还车'
      WHEN gs%10=4 THEN '在租'
      WHEN gs%10=5 THEN '预订'
      WHEN gs%10=6 THEN '已取消'
      ELSE '异常' END,
 CASE WHEN gs%3=0 THEN '长租' ELSE '短租' END,
 200+(gs%20)*10,
 1000+(gs%5)*500,
 'RC'||lpad(gs::text,6,'0')
FROM generate_series(1,120) gs;

-- 6. 融资租赁
INSERT INTO finance_contract (finance_contract_id,contract_no,customer_id,car_id,product_id,down_payment_amount,finance_amount,term_months,interest_rate,balloon_ratio,start_date,end_date,contract_status,settle_date,ownership_transfer_date) VALUES
(1,'FC000001',1,11,1,20000,80000,12,5.25,0,current_date-120,current_date+240,'生效',NULL,NULL),
(2,'FC000002',2,12,2,30000,70000,24,4.90,10,current_date-200,current_date+520,'生效',NULL,NULL),
(3,'FC000003',3,13,3,10000,90000,36,6.00,0,current_date-400,current_date+680,'结清',current_date-30,current_date-20),
(4,'FC000004',4,14,4,40000,60000,24,4.50,20,current_date-500,current_date+220,'结清',current_date-50,current_date-40),
(5,'FC000005',5,15,5,25000,75000,36,5.50,15,current_date-300,current_date+780,'逾期',NULL,NULL),
(6,'FC000006',6,16,1,20000,80000,12,5.25,0,current_date-600,current_date-240,'终止',NULL,NULL),
(7,'FC000007',7,17,2,30000,70000,24,4.90,10,current_date-90,current_date+630,'生效',NULL,NULL),
(8,'FC000008',8,18,3,10000,90000,36,6.00,0,current_date-700,current_date+380,'结清',current_date-10,current_date-5),
(9,'FC000009',9,19,4,40000,60000,24,4.50,20,current_date-150,current_date+570,'生效',NULL,NULL),
(10,'FC000010',10,20,5,25000,75000,36,5.50,15,current_date-350,current_date+730,'逾期',NULL,NULL),
(11,'FC000011',11,21,1,20000,80000,12,5.25,0,current_date-180,current_date+180,'生效',NULL,NULL),
(12,'FC000012',12,22,2,30000,70000,24,4.90,10,current_date-220,current_date+500,'终止',NULL,NULL);

INSERT INTO finance_repay_plan (plan_id,finance_contract_id,period_no,due_date,principal_amount,interest_amount,total_amount,paid_amount,status)
SELECT row_number() over (order by fc.finance_contract_id, p)::int,
 fc.finance_contract_id, p,
 fc.start_date + (p||' months')::interval,
 round(fc.finance_amount/fc.term_months,2),
 round(fc.finance_amount*fc.interest_rate/100/12,2),
 round(fc.finance_amount/fc.term_months,2)+round(fc.finance_amount*fc.interest_rate/100/12,2),
 CASE
  WHEN fc.contract_status='结清' THEN round(fc.finance_amount/fc.term_months,2)+round(fc.finance_amount*fc.interest_rate/100/12,2)
  WHEN fc.contract_status='生效' AND p<=fc.term_months/2 THEN round(fc.finance_amount/fc.term_months,2)+round(fc.finance_amount*fc.interest_rate/100/12,2)
  WHEN fc.contract_status='逾期' AND p<=2 THEN round(fc.finance_amount/fc.term_months,2)+round(fc.finance_amount*fc.interest_rate/100/12,2)
  WHEN fc.contract_status='终止' AND p<=1 THEN round(fc.finance_amount/fc.term_months,2)+round(fc.finance_amount*fc.interest_rate/100/12,2)
  ELSE 0 END,
 CASE
  WHEN fc.contract_status='结清' THEN '已还'
  WHEN fc.contract_status='生效' AND p<=fc.term_months/2 THEN '已还'
  WHEN fc.contract_status='逾期' AND p<=2 THEN '已还'
  WHEN fc.contract_status='逾期' AND p=3 THEN '逾期'
  WHEN fc.contract_status='终止' AND p<=1 THEN '已还'
  ELSE '未还' END
FROM finance_contract fc
CROSS JOIN generate_series(1, fc.term_months) p;

-- 7. 销售、采购、处置
INSERT INTO sales_order (sales_order_id,order_no,customer_id,car_id,sales_branch_id,sales_staff_id,channel_name,channel_type,order_status,deal_price,discount_amount,deposit_amount,delivery_time,delivery_mileage,transfer_time,license_plate,commission_amount,commission_status,contract_no)
SELECT gs,
 'SO'||lpad(gs::text,6,'0'),
 1+((gs-1)%40),
 20+gs,
 4+((gs-1)%2),
 1+((gs-1)%20),
 CASE (gs-1)%4 WHEN 0 THEN '门店直销' WHEN 1 THEN '电商平台' WHEN 2 THEN '车商合作' ELSE '渠道合作' END,
 CASE (gs-1)%4 WHEN 0 THEN '直销' WHEN 1 THEN '线上' WHEN 2 THEN '车商' ELSE '渠道合作' END,
 CASE WHEN gs%4=0 THEN '已订' WHEN gs%4=1 THEN '已交付' WHEN gs%4=2 THEN '已过户' ELSE '已取消' END,
 80000+(gs%20)*5000,
 1000+(gs%5)*200,
 5000,
 CASE WHEN gs%4 IN (1,2) THEN now()-(gs||' days')::interval ELSE NULL END,
 CASE WHEN gs%4 IN (1,2) THEN 10000+gs*100 ELSE NULL END,
 CASE WHEN gs%4=2 THEN now()-((gs-1)||' days')::interval ELSE NULL END,
 CASE WHEN gs%4=2 THEN '京A'||lpad(gs::text,5,'0') ELSE NULL END,
 CASE WHEN (gs-1)%4=0 THEN 0 ELSE 2000+gs*100 END,
 CASE WHEN (gs-1)%4=0 THEN '无需结算' ELSE '待结算' END,
 'SC'||lpad(gs::text,6,'0')
FROM generate_series(1,40) gs;

INSERT INTO purchase_record (purchase_id,purchase_no,car_id,supplier_id,purchase_branch_id,purchase_location,purchase_time,purchase_cost,status)
SELECT gs,
 'PO'||lpad(gs::text,6,'0'),
 gs,
 1+((gs-1)%10),
 1+((gs-1)%8),
 '地点'||gs,
 now()-((gs*5)||' days')::interval,
 50000+gs*1500,
 CASE WHEN gs%10=0 THEN '已下单' WHEN gs%10=1 THEN '已取消' ELSE '已入库' END
FROM generate_series(1,60) gs;

INSERT INTO vehicle_disposal (disposal_id,car_id,disposal_method,appraiser,appraisal_time,appraisal_price,condition_grade,list_price,deal_price,buyer_name,disposal_time,status,sales_order_id)
SELECT gs,
 45+gs,
 CASE (gs-1)%4 WHEN 0 THEN '零售' WHEN 1 THEN '拍卖' WHEN 2 THEN '批发' ELSE '报废' END,
 '评估师'||gs,
 now()-((gs*10)||' days')::interval,
 30000+gs*1000,
 CASE (gs-1)%6 WHEN 0 THEN '准新车' WHEN 1 THEN '优' WHEN 2 THEN '良' WHEN 3 THEN '一般' WHEN 4 THEN '事故' ELSE '待报废' END,
 35000+gs*1000,
 CASE WHEN gs%4=0 THEN NULL ELSE 32000+gs*1000 END,
 CASE WHEN gs%4=0 THEN NULL ELSE '买方'||gs END,
 CASE WHEN gs%4=0 THEN NULL ELSE now()-((gs*5)||' days')::interval END,
 CASE WHEN gs%4=0 THEN '待处置' WHEN gs%4=1 THEN '处置中' WHEN gs%4=2 THEN '已完成' ELSE '已取消' END,
 NULL
FROM generate_series(1,15) gs;

-- 制造一条“零售已完成且关联销售订单”的处置记录
UPDATE vehicle_disposal SET status='已完成', disposal_method='零售', sales_order_id=26 WHERE disposal_id=1;

-- 8. 维修与保险
INSERT INTO maintenance_order (maintenance_id,car_id,supplier_id,branch_id,order_type,in_time,out_time,mileage,total_cost,rent_order_id,status)
SELECT gs,
 1+((gs-1)%30),
 CASE WHEN gs%3=0 THEN 2 ELSE 3 END,
 7,
 CASE (gs-1)%3 WHEN 0 THEN '保养' WHEN 1 THEN '维修' ELSE '事故' END,
 now()-((gs*5)||' days')::interval,
 CASE WHEN gs%4=0 THEN NULL ELSE now()-((gs*5-2)||' days')::interval END,
 20000+gs*1000,
 500+gs*100,
 CASE WHEN (gs-1)%3=2 THEN 1+((gs-1)%120) ELSE NULL END,
 CASE WHEN gs%4=0 THEN '待维修' WHEN gs%4=1 THEN '维修中' WHEN gs%4=2 THEN '已完成' ELSE '已取消' END
FROM generate_series(1,30) gs;

INSERT INTO insurance_record (record_id,car_id,insurer_supplier_id,policy_no,insurance_type,start_date,end_date,insured_amount,premium,accident_time,report_no,assessed_loss,claim_amount,liability_party,maintenance_order_id,status)
SELECT gs,
 1+((gs-1)%40),
 CASE WHEN gs%2=0 THEN 4 ELSE 5 END,
 'POL'||lpad(gs::text,10,'0'),
 CASE (gs-1)%4 WHEN 0 THEN '交强险' WHEN 1 THEN '车损险' WHEN 2 THEN '第三者责任险' ELSE '座位险' END,
 current_date-(gs*10),
 current_date+(365-gs*10),
 100000+gs*10000,
 3000+gs*100,
 CASE WHEN gs%3=0 THEN now()-(gs||' days')::interval ELSE NULL END,
 CASE WHEN gs%3=0 THEN 'REP'||lpad(gs::text,8,'0') ELSE NULL END,
 CASE WHEN gs%3=0 THEN 5000+gs*200 ELSE NULL END,
 CASE WHEN gs%3=0 THEN 4000+gs*200 ELSE NULL END,
 CASE WHEN gs%3=0 THEN CASE (gs-1)%3 WHEN 0 THEN '租客全责' WHEN 1 THEN '对方全责' ELSE '双方同责' END ELSE NULL END,
 CASE WHEN gs%3=0 THEN 1+((gs-1)%30) ELSE NULL END,
 CASE WHEN gs%4=0 THEN '有效' WHEN gs%4=1 THEN '理赔中' WHEN gs%4=2 THEN '已结案' ELSE '失效' END
FROM generate_series(1,40) gs;

-- 9. 结算单（13 种 biz_type，各 20 条，共 260 条）
-- 租赁租金 1-20
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT gs,'B'||lpad(gs::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'租赁租金',1+((gs-1)%120),
 1000+gs*10,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5=0 THEN 0 WHEN gs%5=1 THEN (1000+gs*10)/2 WHEN gs%5=2 THEN 1000+gs*10 ELSE 0 END,
 (1000+gs*10)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5=0 THEN 0 WHEN gs%5=1 THEN (1000+gs*10)/2 WHEN gs%5=2 THEN 1000+gs*10 ELSE 0 END,
 current_date-(gs*2),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 租赁押金 21-40
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 20+gs,'B'||lpad((20+gs)::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'租赁押金',1+((gs-1)%120),
 1000,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 500 ELSE 1000 END,
 1000-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 500 ELSE 1000 END,
 current_date-(gs*2),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 租赁押金退还 41-60
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 40+gs,'B'||lpad((40+gs)::text,6,'0'),'应付','客户',1+((gs-1)%40),NULL,'租赁押金退还',1+((gs-1)%120),
 500,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 250 ELSE 500 END,
 500-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 250 ELSE 500 END,
 current_date-(gs*2),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 租赁违约金 61-80
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 60+gs,'B'||lpad((60+gs)::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'租赁违约金',1+((gs-1)%120),
 200,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 100 ELSE 200 END,
 200-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 100 ELSE 200 END,
 current_date-(gs*2),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 销售车款 81-100
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 80+gs,'B'||lpad((80+gs)::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'销售车款',1+((gs-1)%40),
 80000+gs*1000,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (80000+gs*1000)/2 WHEN gs%5=2 THEN 80000+gs*1000 ELSE 0 END,
 (80000+gs*1000)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (80000+gs*1000)/2 WHEN gs%5=2 THEN 80000+gs*1000 ELSE 0 END,
 current_date-(gs*3),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 融资首付 101-120
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 100+gs,'B'||lpad((100+gs)::text,6,'0'),'应收','客户',1+((gs-1)%12),NULL,'融资首付',1+((gs-1)%12),
 20000,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 10000 ELSE 20000 END,
 20000-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN 10000 ELSE 20000 END,
 current_date-(gs*3),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 融资还款 121-140（biz_id 对应 plan_id 1-20，唯一）
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 120+gs,'B'||lpad((120+gs)::text,6,'0'),'应收','客户',1+((gs-1)%12),NULL,'融资还款',gs,
 5000+gs*100,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (5000+gs*100)/2 WHEN gs%5=2 THEN 5000+gs*100 ELSE 0 END,
 (5000+gs*100)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (5000+gs*100)/2 WHEN gs%5=2 THEN 5000+gs*100 ELSE 0 END,
 current_date-(gs*4),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 维修费 141-160
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 140+gs,'B'||lpad((140+gs)::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'维修费',1+((gs-1)%30),
 500+gs*100,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (500+gs*100)/2 WHEN gs%5=2 THEN 500+gs*100 ELSE 0 END,
 (500+gs*100)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (500+gs*100)/2 WHEN gs%5=2 THEN 500+gs*100 ELSE 0 END,
 current_date-(gs*2),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 采购款 161-180
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 160+gs,'B'||lpad((160+gs)::text,6,'0'),'应付','供应商',NULL,1+((gs-1)%10),'采购款',1+((gs-1)%60),
 50000+gs*1000,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (50000+gs*1000)/2 WHEN gs%5=2 THEN 50000+gs*1000 ELSE 0 END,
 (50000+gs*1000)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (50000+gs*1000)/2 WHEN gs%5=2 THEN 50000+gs*1000 ELSE 0 END,
 current_date-(gs*5),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 渠道佣金 181-200
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 180+gs,'B'||lpad((180+gs)::text,6,'0'),'应付','供应商',NULL,1+((gs-1)%10),'渠道佣金',1+((gs-1)%40),
 2000+gs*100,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (2000+gs*100)/2 WHEN gs%5=2 THEN 2000+gs*100 ELSE 0 END,
 (2000+gs*100)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (2000+gs*100)/2 WHEN gs%5=2 THEN 2000+gs*100 ELSE 0 END,
 current_date-(gs*3),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 保险保费 201-220
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 200+gs,'B'||lpad((200+gs)::text,6,'0'),'应付','供应商',NULL,CASE WHEN gs%2=0 THEN 4 ELSE 5 END,'保险保费',1+((gs-1)%40),
 3000+gs*100,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (3000+gs*100)/2 WHEN gs%5=2 THEN 3000+gs*100 ELSE 0 END,
 (3000+gs*100)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (3000+gs*100)/2 WHEN gs%5=2 THEN 3000+gs*100 ELSE 0 END,
 current_date-(gs*4),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 保险理赔 221-240（应收供应商，供应商欠公司）
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 220+gs,'B'||lpad((220+gs)::text,6,'0'),'应收','供应商',NULL,CASE WHEN gs%2=0 THEN 4 ELSE 5 END,'保险理赔',1+((gs-1)%40),
 4000+gs*200,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (4000+gs*200)/2 WHEN gs%5=2 THEN 4000+gs*200 ELSE 0 END,
 (4000+gs*200)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (4000+gs*200)/2 WHEN gs%5=2 THEN 4000+gs*200 ELSE 0 END,
 current_date-(gs*4),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 处置款 241-260
INSERT INTO settlement_bill (bill_id,bill_no,settle_direction,party_type,customer_id,supplier_id,biz_type,biz_id,due_amount,paid_amount,unpaid_amount,due_date,status)
SELECT 240+gs,'B'||lpad((240+gs)::text,6,'0'),'应收','客户',1+((gs-1)%40),NULL,'处置款',1+((gs-1)%15),
 30000+gs*1000,
 CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (30000+gs*1000)/2 WHEN gs%5=2 THEN 30000+gs*1000 ELSE 0 END,
 (30000+gs*1000)-CASE WHEN gs%5=4 THEN 0 WHEN gs%5 IN (0,3) THEN 0 WHEN gs%5=1 THEN (30000+gs*1000)/2 WHEN gs%5=2 THEN 30000+gs*1000 ELSE 0 END,
 current_date-(gs*3),
 CASE gs%5 WHEN 0 THEN '未结' WHEN 1 THEN '部分结清' WHEN 2 THEN '已结清' WHEN 3 THEN '逾期' ELSE '取消' END
FROM generate_series(1,20) gs;

-- 10. 收付款流水（正常收付 + 部分收付 + 退款，共 400 笔）
INSERT INTO payment_record (payment_id,bill_id,pay_direction,amount,pay_method,pay_time,external_trade_no,is_refund,operator_staff_id)
SELECT gs,
       b.bill_id,
       CASE WHEN gs%7=0 THEN '付款' ELSE '收款' END,
       100+(gs%50)*10,
       CASE (gs-1)%4 WHEN 0 THEN '现金' WHEN 1 THEN 'POS' WHEN 2 THEN '银行转账' ELSE '微信' END,
       now()-(gs||' hours')::interval,
       'EXT'||lpad(gs::text,10,'0'),
       CASE WHEN gs%10=0 THEN true ELSE false END,
       1+((gs-1)%20)
FROM generate_series(1,400) gs
JOIN LATERAL (
    SELECT bill_id
    FROM settlement_bill
    WHERE status <> '取消'
    ORDER BY bill_id
    OFFSET ((gs-1) % (SELECT count(*) FROM settlement_bill WHERE status <> '取消')) LIMIT 1
) b ON true;

-- 11. 序列修正
DO $$
DECLARE r record;
BEGIN
    FOR r IN
        SELECT c.relname AS tbl, a.attname AS col,
               pg_get_serial_sequence(c.relname, a.attname) AS seq
        FROM pg_class c
        JOIN pg_attribute a ON a.attrelid = c.oid
        WHERE c.relnamespace = 'car_biz'::regnamespace
          AND c.relkind = 'r'
          AND pg_get_serial_sequence(c.relname, a.attname) IS NOT NULL
    LOOP
        EXECUTE format('SELECT setval(%L, COALESCE((SELECT MAX(%I) FROM %I), 1))',
                       r.seq, r.col, r.tbl);
    END LOOP;
END $$;

-- 12. 重新启用循环外键
ALTER TABLE service_staff
    ADD CONSTRAINT fk_staff_branch FOREIGN KEY (branch_id)
    REFERENCES branch_info (branch_id) ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE branch_info
    ADD CONSTRAINT fk_branch_manager FOREIGN KEY (manager_staff_id)
    REFERENCES service_staff (staff_id) ON UPDATE CASCADE ON DELETE RESTRICT;

COMMIT;

-- =============================================================================
-- 场景校验：以下查询应全部返回 count > 0
-- =============================================================================
SELECT '只租不卖车辆' AS scenario, count(*) FROM car_info WHERE is_rentable AND NOT is_sellable
UNION ALL SELECT '双上架可用库存', count(*) FROM vehicle_stock WHERE stock_status='可用' AND is_rent_listed AND is_sale_listed
UNION ALL SELECT '在租未还车辆', count(*) FROM rent_order WHERE rent_end_time IS NULL
UNION ALL SELECT '异地还车订单', count(*) FROM rent_order WHERE pickup_branch_id <> return_branch_id
UNION ALL SELECT '融资逾期合同', count(*) FROM finance_contract WHERE contract_status='逾期'
UNION ALL SELECT '融资已结清合同', count(*) FROM finance_contract WHERE contract_status='结清'
UNION ALL SELECT '销售已过户订单', count(*) FROM sales_order WHERE order_status='已过户'
UNION ALL SELECT '处置零售已完成', count(*) FROM vehicle_disposal WHERE disposal_method='零售' AND status='已完成'
UNION ALL SELECT '维修关联租赁', count(*) FROM maintenance_order WHERE rent_order_id IS NOT NULL
UNION ALL SELECT '保险有理赔', count(*) FROM insurance_record WHERE claim_amount IS NOT NULL
UNION ALL SELECT '结算已取消单', count(*) FROM settlement_bill WHERE status='取消'
UNION ALL SELECT '流水退款记录', count(*) FROM payment_record WHERE is_refund = true;