"""Reviewed line edits for the uploaded v26 inventory snapshot only."""
EDITS={'cli.py': ('a601afe08614ff1112b4e66079cb9ff2b2597fbb3d52abe99d2c453c6790d4b2',
            [(2, 2, 'import csv\n'),
             (8, 8, '    _ensure_product_exists,\n'),
             (21,
              23,
              '    price = f"{p.price_cents//100}.{p.price_cents%100:02d}"\n'
              '    csv.writer(sys.stdout).writerow([p.sku,p.name,price,p.stock])\n'),
             (110, 111, '            prod = _ensure_product_exists(conn,args.sku)\n'),
             (125, 126, '            print(f"{total_cents//100}.{total_cents%100:02d}")\n')]),
 'db.py': ('776e244793956812d7e7e06f2acf95f05530fc530657b72c1f1dae30e05b26de',
           [(68,
             70,
             '    if type(delta) is not int or delta == 0:\n'
             '        raise ValueError("Delta must be a nonzero integer")\n'),
            (74, 75, '        cur.execute("BEGIN IMMEDIATE")\n')]),
 'service.py': ('8f9859b32c75384da30b65cf4abf097c1136375d2d20b1071d3024ba090e8ca3',
                [(33, 34, '    if not isinstance(sku,str) or not sku.strip():\n'),
                 (35, 36, '    if not isinstance(name,str) or not name.strip():\n'),
                 (37, 38, '    if type(stock) is not int or stock < 0:\n'),
                 (62, 62, '    except Exception:\n        conn.rollback()\n        raise\n'),
                 (84, 85, '        if not isinstance(name,str) or not name.strip():\n'),
                 (135, 136, '    pattern = query.lower()\n'),
                 (140, 141, '        WHERE instr(lower(sku), ?) OR instr(lower(name), ?)\n'),
                 (219, 220, '            price_dollars = f"{price_cents//100}.{price_cents%100:02d}"\n')]),
 'test_cli.py': ('9834ac6aa0ceb47c3611023b1c59d555377600dc1d0506816c8a9593453aa22c',
                 [(19, 19, '        self.cmd=[sys.executable,"cli.py","--db",self.db_path]\n'),
                  (25,
                   26,
                   "        add(self.conn, 'SKU1', 'Product 1', '10.00', 10)\n"
                   '        r=subprocess.run(self.cmd+["add","SKU1","Other","1"],capture_output=True)\n'
                   '        self.assertNotEqual(r.returncode,0)\n'
                   '        self.assertTrue(r.stderr)\n'),
                  (27, 28, "            add(self.conn, 'SKU1', 'Another Product', '20.00', 5)\n"),
                  (30,
                   31,
                   "        add(self.conn, 'SKU2', 'Product 2', '15.00', 5)\n"
                   '        r=subprocess.run(self.cmd+["move","SKU2","-10"],capture_output=True)\n'
                   '        self.assertNotEqual(r.returncode,0)\n'
                   '        self.assertEqual(history(self.conn,"SKU2"),[5])\n'),
                  (35,
                   37,
                   "        add(self.conn, 'ABC123', 'Alpha', '5.00', 10)\n"
                   "        add(self.conn, 'xyz789', 'Beta', '6.00', 15)\n"
                   '        '
                   'self.assertEqual(subprocess.check_output(self.cmd+["search","abc"],text=True).strip(),"ABC123,Alpha,5.00,10")\n'),
                  (45,
                   47,
                   "        add(self.conn, 'SKU3', 'Low1', '7.00', 2)\n"
                   "        add(self.conn, 'SKU4', 'Low2', '8.00', 5)\n"
                   '        '
                   'self.assertEqual(subprocess.check_output(self.cmd+["low","2"],text=True).strip(),"SKU3,Low1,7.00,2")\n'),
                  (53,
                   55,
                   "        add(self.conn, 'SKU5', 'ExportItem', '12.34', 20)\n"
                   "        add(self.conn, 'SKU6', 'AnotherItem', '56.78', 30)\n"),
                  (58,
                   58,
                   '        before=Path(csv_path).read_bytes()\n'
                   '        subprocess.run(self.cmd+["export",csv_path],check=True)\n'
                   '        self.assertEqual(Path(csv_path).read_bytes(),before)\n'),
                  (100,
                   101,
                   '        self.assertEqual(hist, [5, 3])\n'
                   '        '
                   'self.assertEqual(subprocess.check_output(self.cli_cmd+["history","SKU001"],text=True).splitlines(),["5","3"])\n'),
                  (104, 105, '        self.assertEqual(hist, [5, 3, -2])\n'),
                  (117, 118, "        self.assertEqual(search(self.conn,'UPD_SKU')[0].stock,5)\n")]),
 'test_service.py': ('a87536f32a2413b3951208fa0f50afa02b7dd92ab5efbc8feb2ba779285e4f34',
                     [(149, 150, "        self.assertEqual(history(self.conn, 'SKU1'), [10, -10])\n"),
                      (174,
                       175,
                       "        self.assertEqual([p.sku for p in low_list], ['AAA', 'ZZZ'])\n"
                       "        self.assertEqual([p.sku for p in low(self.conn, 10)], ['AAA', 'SKU1', "
                       "'ZZZ'])\n")]),
 'validation.py': ('c80180f1c1d8758d2a2d992abcf24bc02a6fb1bacc10c5049cdaf9f0e188f52b', [])}
