"""各上下文的仓储实现（异步 ORM）。

约定：继承 ``BaseEntityRepository``，返回领域对象；不自己开 / 提交事务
（事务边界在 ``@transaction`` / ``transaction_scope``）。
"""
