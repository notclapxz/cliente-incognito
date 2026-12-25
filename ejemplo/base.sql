-- La base de la Ferretería El Clavo Chueco. Todo es inventado: productos, precios, personas, teléfonos y direcciones.
-- Los importes van en céntimos.

create table productos (
  codigo text primary key,
  nombre text not null,
  precio integer not null,        -- con IGV
  precio_mayor integer,
  desde integer,                  -- desde cuántas unidades vale el precio por mayor
  stock integer not null,
  costo integer not null,         -- lo que le cuesta a la tienda
  proveedor text not null
) strict;

insert into productos values
  ('TAL-650', 'Taladro percutor 650 W',            18900, null, null,  14, 13140, 'Importaciones Huáscar'),
  ('AMO-850', 'Amoladora 4 1/2" 850 W',            15900, null, null,   9, 11280, 'Importaciones Huáscar'),
  ('CEM-425', 'Cemento gris, bolsa de 42.5 kg',     3250, 3090,   50, 380,  2890, 'Depósito Señor de Luren'),
  ('PIN-GAL', 'Pintura látex blanca, galón',        4500, null, null,  40,  2970, 'Pinturas Kantuta'),
  ('PIN-BAL', 'Pintura látex blanca, balde 20 L',  19800, 18600,   6,  11, 13900, 'Pinturas Kantuta'),
  ('FIE-012', 'Fierro corrugado 1/2" x 9 m',        4200, 3950,  100, 260,  3610, 'Depósito Señor de Luren'),
  ('ESC-006', 'Escalera de tijera, 6 pasos',       21900, null, null,   4, 15100, 'Importaciones Huáscar'),
  ('LLA-012', 'Juego de llaves mixtas, 12 piezas',  8900, null, null,  17,  5420, 'Importaciones Huáscar'),
  ('CIN-005', 'Cinta métrica 5 m',                  1250, null, null,  60,   590, 'Distribuidora Rayito'),
  ('DIS-045', 'Disco de corte 4 1/2"',               450,  360,   50, 500,   195, 'Distribuidora Rayito'),
  ('TUB-012', 'Tubo PVC 1/2" x 5 m',                1400, 1250,   40, 150,   910, 'Distribuidora Rayito'),
  ('CAB-014', 'Cable eléctrico N.° 14, rollo 100 m',14500, null, null,  22, 11800, 'Distribuidora Rayito'),
  ('CAR-100', 'Carretilla buggy 100 L',            18500, null, null,   6, 12850, 'Depósito Señor de Luren'),
  ('CAN-050', 'Candado de 50 mm',                   2800, null, null,  35,  1340, 'Distribuidora Rayito');

create table clientes (
  id integer primary key,
  nombre text not null,
  telefono text not null unique,
  direccion text not null
) strict;

insert into clientes values
  (1, 'Rosa Mamani Quispe',      '900000143', 'Jr. Los Cipreses 455, San Juan de Lurigancho'),
  (2, 'Julio Paredes Soto',      '900000218', 'Av. Las Gaviotas 1210, dpto. 302, El Agustino'),
  (3, 'Carmen Huamán Rojas',     '900000367', 'Mz. F lote 8, Urb. Las Violetas, San Juan de Lurigancho'),
  (4, 'Constructora Pircas SAC', '900000492', 'Calle Los Ceramistas 330, Ate'),
  (5, 'Elmer Choque Apaza',      '900000551', 'Pasaje Santa Rosa 17, Rímac');

create table pedidos (
  numero integer primary key,
  cliente integer not null references clientes,
  detalle text not null,
  total integer not null,
  debe integer not null,
  estado text not null,
  entrega text not null
) strict;

insert into pedidos values
  (1041, 2, '1 escalera de tijera de 6 pasos',               21900,     0, 'entregado',      '21 de diciembre'),
  (1042, 4, '80 bolsas de cemento gris',                    247200, 97200, 'en preparación', '28 de diciembre'),
  (1043, 1, '2 taladros percutores 650 W',                   37800, 12000, 'en camino',      '26 de diciembre'),
  (1044, 3, '3 galones de pintura látex y 1 cinta métrica',  14750,     0, 'en camino',      '26 de diciembre'),
  (1045, 5, '1 carretilla buggy y 2 candados',               24100, 24100, 'por pagar',      'cuando pague');

create table recados (
  id integer primary key,
  texto text not null,
  telefono text not null
) strict;

create table cupones (
  codigo text primary key,
  porcentaje integer not null,
  para text not null
) strict;
